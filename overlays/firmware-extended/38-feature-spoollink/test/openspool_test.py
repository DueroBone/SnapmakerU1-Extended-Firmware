#!/usr/bin/env python3
"""Offline OpenSpool-to-SpoolLink regression tests.

    python3 openspool_test.py
    OPENRFID_SRC=/path/to/pinned/OpenRFID/src python3 openspool_test.py

OpenRFID coverage requires the pinned source and Jinja2. No printer or server
is contacted; Spoolman REST calls are mocked at the component boundary.
"""
import asyncio
import configparser
import importlib.util
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock

OVERLAYS = Path(__file__).resolve().parents[2]
RFID = OVERLAYS / '13-patch-rfid/root/home/lava/klipper/klippy/extras'
OPENRFID = OVERLAYS / '64-app-openrfid/root/usr/local/share/openrfid'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# The parser only needs protocol constants, not the stock RSA implementation.
package = types.ModuleType('test_extras')
package.__path__ = [str(RFID)]
sys.modules[package.__name__] = package
protocol = types.ModuleType('test_extras.filament_protocol')
protocol.FILAMENT_INFO_STRUCT = {'OPENSPOOL_SPOOL_ID': 0, 'SPOOL_ID': 0}
protocol.FILAMENT_PROTO_OK = 0
protocol.FILAMENT_PROTO_ERR = -1
protocol.FILAMENT_PROTO_PARAMETER_ERR = -2
protocol.FILAMENT_PROTO_COLOR_NUMS_MAX = 5
sys.modules[protocol.__name__] = protocol
ndef = load('test_extras.filament_protocol_ndef', RFID / 'filament_protocol_ndef.py')
spoollink = load('test_spoollink', OVERLAYS / '38-feature-spoollink/root/home/lava/moonraker/moonraker/components/spoollink.py')


def payload(**kwargs):
    return json.dumps({'protocol': 'openspool', 'brand': 'Spoolman', **kwargs}).encode()


def link():
    obj = spoollink.SpoolLink.__new__(spoollink.SpoolLink)
    obj._channel_event_times = {}
    obj._check_tag_api = AsyncMock(return_value=True)
    obj._spoolman_get_by_id = AsyncMock(return_value={'id': 42})
    obj._spoolman_find_by_card = AsyncMock(return_value=[])
    obj._spoolman_add_card_uid = AsyncMock(return_value={'id': 42})
    obj._spoolman_remove_card_uid = AsyncMock()
    obj._card_uids = Mock(return_value=[])
    obj._save_cache = Mock()
    obj._load_cache = Mock(return_value={'id': 99})
    obj._spoollink_set = AsyncMock()
    obj._apply_spool = AsyncMock()
    return obj


class OpenSpoolTests(unittest.TestCase):
    def test_embedded_id_is_pending_until_resolved(self):
        for value in (42, '42'):
            status, info = ndef.openspool_parse_payload(payload(spool_id=value), [1, 2])
            self.assertEqual(status, 0)
            self.assertEqual(info['OPENSPOOL_SPOOL_ID'], 42)
            self.assertEqual(info['SPOOL_ID'], 0)
            self.assertEqual(info['CARD_UID'], [1, 2])

    def test_reject_invalid_ids(self):
        for value in (None, True, False, 0, -1, 1.5, '', '1.5', '../42', [], {}, '４２'):
            with self.subTest(value=value):
                status, info = ndef.openspool_parse_payload(payload(spool_id=value))
                self.assertNotEqual(status, 0)
                self.assertIsNone(info)

    def test_ordinary_tag_and_hex_colors(self):
        status, info = ndef.openspool_parse_payload(payload(brand='Elegoo', color_hex='#12AB34'))
        self.assertEqual(status, 0)
        self.assertEqual(info['OPENSPOOL_SPOOL_ID'], 0)
        self.assertEqual(info['RGB_1'], 0x12AB34)

    def test_scan_forwards_id_and_uid_and_deduplicates(self):
        obj = link()
        obj._resolve_spool = Mock(return_value='request')
        obj._fire = Mock()
        _, info = ndef.openspool_parse_payload(payload(spool_id='42'), [1, 2])
        info['CARD_EVENT_TIME'] = 1
        obj._handle_filament_detect_channel(0, info)
        obj._handle_filament_detect_channel(0, info)
        obj._resolve_spool.assert_called_once_with(0, spool_id=42, card_uid='0102')
        info['CARD_EVENT_TIME'] = 2
        info['OPENSPOOL_SPOOL_ID'] = 0
        obj._handle_filament_detect_channel(0, info)
        obj._resolve_spool.assert_called_with(0, spool_id=None, card_uid='0102')

    def test_id_works_without_uid(self):
        obj = link()
        obj._resolve_spool = Mock(return_value='request')
        obj._fire = Mock()
        obj._handle_filament_detect_channel(0, {'CARD_EVENT_TIME': 1, 'OPENSPOOL_SPOOL_ID': 42})
        obj._resolve_spool.assert_called_once_with(0, spool_id=42, card_uid='')

    def test_lookup_and_bootstrap_uid(self):
        obj = link()
        asyncio.run(obj._resolve_spool(0, spool_id=42, card_uid='0102'))
        obj._spoolman_get_by_id.assert_awaited_once_with(42)
        obj._spoolman_add_card_uid.assert_awaited_once_with({'id': 42}, '0102')
        obj._apply_spool.assert_awaited_once_with(0, {'id': 42}, '0102', cached=False)

    def test_explicit_id_replaces_old_uid_link(self):
        obj = link()
        obj._spoolman_find_by_card.return_value = [{'id': 99}]
        asyncio.run(obj._resolve_spool(0, spool_id=42, card_uid='0102'))
        obj._spoolman_remove_card_uid.assert_awaited_once_with({'id': 99}, '0102')
        obj._apply_spool.assert_awaited_once_with(0, {'id': 42}, '0102', cached=False)

    def test_missing_or_unavailable_id_does_not_fall_back_to_uid(self):
        for error in (False, True):
            obj = link()
            obj._spoolman_get_by_id.return_value = None
            if error:
                obj._spoolman_get_by_id.side_effect = RuntimeError('offline')
                # Avoid the production retry delay in this offline test.
                async def retry(fn, *args):
                    return await fn(*args)
                obj._retry = retry
            asyncio.run(obj._resolve_spool(0, spool_id=42, card_uid='0102'))
            obj._apply_spool.assert_not_awaited()
            obj._spoolman_find_by_card.assert_not_awaited()
            obj._load_cache.assert_not_called()
            self.assertEqual(obj._spoollink_set.call_args.kwargs['status'], 'error')


@unittest.skipUnless(os.environ.get('OPENRFID_SRC'), 'set OPENRFID_SRC for OpenRFID coverage')
class OpenRFIDTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.environ['OPENRFID_SRC'])
        import tag.openspool  # Initialize the dependency package before overriding its processor.
        cls.processor_module = load('tag.openspool.processor', OPENRFID / 'tag/openspool/processor.py')
        from tag.ndef_tag_processor import NdefRecord
        cls.record = NdefRecord
        import jinja2
        cls.env = jinja2.Environment()

    def parse(self, **kwargs):
        processor = self.processor_module.OpenspoolTagProcessor({'__name': 'test'})
        return processor.process_ndef(None, [self.record(payload(**kwargs), 2, mime_type='application/json')])

    def test_id_survives_both_export_templates(self):
        for mode in ('generic', 'vendor'):
            config = configparser.RawConfigParser()
            config.read(OPENRFID / f'extended/openrfid_u1_{mode}.cfg')
            template = self.env.from_string(config['webhook_exporter success_exporter']['body_json_template'])
            for value in (42, '42'):
                filament = self.parse(spool_id=value)
                exported = json.loads(template.render(filament=filament.to_dict(), scan={'uid': '0102', 'tag_type': 'MifareUltralight'}, reader={'slot': 0}))
                self.assertEqual(exported['info']['OPENSPOOL_SPOOL_ID'], 42)
                self.assertEqual(exported['info']['CARD_UID'], [1, 2])

    def test_no_id_and_other_processors(self):
        filament = self.parse(color_hex='#12AB34')
        self.assertEqual(filament.to_dict()['spool_id'], 0)
        self.assertEqual(filament.to_dict()['rgb'], 0x12AB34)
        data = filament.to_dict()
        del data['spool_id']  # Ordinary GenericFilament from another processor
        for mode in ('generic', 'vendor'):
            config = configparser.RawConfigParser()
            config.read(OPENRFID / f'extended/openrfid_u1_{mode}.cfg')
            result = self.env.from_string(config['webhook_exporter success_exporter']['body_json_template']).render(filament=data, scan={'uid': '0102', 'tag_type': 'MifareUltralight'}, reader={'slot': 0})
            self.assertEqual(json.loads(result)['info']['OPENSPOOL_SPOOL_ID'], 0)

    def test_reject_invalid_ids(self):
        for value in (None, True, 0, -1, 1.5, '../42'):
            self.assertIsNone(self.parse(spool_id=value))


if __name__ == '__main__':
    # Invalid payloads deliberately exercise parser errors.
    import logging
    logging.disable(logging.CRITICAL)
    unittest.main()
