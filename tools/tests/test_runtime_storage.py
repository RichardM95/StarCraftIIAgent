"""Storage regressions use only synthetic Components and private runtime roots."""
from concurrent.futures import ThreadPoolExecutor
import os
import stat
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runtime_storage as rs
import runtime_idle as idle
import runtime_pins as pins
import runtime_archives as archives
import sc2_integration_runtime as runtime
from runtime_inventory import inventory


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name).resolve() / 'suite'
        self.base = self.workspace / '.runtime'
        self.source = self.workspace.parent / 'TestMod.SC2Mod'
        self.source.mkdir()
        self.store = rs.Store(self.base)
        for module in (runtime, rs):
            ctx = patch.object(module, 'WORKSPACE', self.workspace)
            ctx.start()
            self.addCleanup(ctx.stop)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('SC2_AGENT_RUNTIME_ROOT', None)

    def start(self, purpose='development'):
        return self.store.start('验证 / 复用', purpose, self.source)

    def finish(self, purpose='development', size=10):
        item = self.start(purpose)
        (Path(item['path']) / 'copy').write_bytes(b'a' * size)
        self.store.finish(item['id'])
        return Path(item['path'])

    def test_pin_reason_and_consumer_do_not_disappear_on_finish(self):
        item = self.start()
        key, path = item['id'], Path(item['path'])
        self.store.pin(key, True, 'UI baseline', ['external'])
        runtime.renew_task(path)
        self.store.finish(key)
        result = pins.review_locked(self.store, self.source, self.store.records())
        row, = result['rows']
        self.assertEqual(row['reason'], 'UI baseline')
        self.assertEqual(row['declared'], ['external'])
        self.assertEqual(row['last_use']['action'], 'finish')
        self.assertEqual(row['last_reference']['reference'], str(path))
        self.assertIn('referenced', row['blockers'])
        with patch.object(rs.time, 'time', return_value=item['created'] + 600):
            runtime.renew_task(path)
        self.assertEqual(self.store.records()[key]['last_use']['action'], 'access')

    def test_reader_after_unpin_renews_protection(self):
        item = self.start()
        token = item['id']
        self.store.pin(token, True)
        self.store.finish(token)
        self.store.pin(token, False)
        runtime.renew_task(item['path'])
        current = self.store.records()[token]
        self.assertTrue(current['pinned'])
        self.assertEqual(current['pin_info']['reason'], 'reuse_after_unpin')

    def test_periodic_pin_review_is_advisory_and_cached(self):
        item = self.start()
        self.store.pin(item['id'], True, 'evidence')
        with patch.object(rs.time, 'time', return_value=item['created'] + pins.STALE + 60):
            result = self.store.cleanup()
            self.assertIn(item['id'], result['projects'][str(self.source)]['pin_review']['due'])
            with patch.object(pins, 'scan', side_effect=AssertionError('early rescan')):
                self.assertFalse(self.store.cleanup()['removed'])
            self.assertTrue(self.store.records()[item['id']]['pinned'])

    def test_unpin_blocks_script_and_rechecks_before_reclamation(self):
        item = self.start()
        key, path = item['id'], Path(item['path'])
        self.store.pin(key, True)
        self.store.finish(key, failed=True)
        script = self.base / 'driver.py'
        script.write_text(path.name, encoding='utf8')
        with self.assertRaisesRegex(ValueError, 'pin_referenced'):
            self.store.pin(key, False)
        script.unlink()
        self.store.pin(key, False)
        with patch.object(rs.time, 'time', return_value=item['created'] + pins.STALE + 60):
            script.write_text(key, encoding='utf8')
            self.assertFalse(self.store.cleanup()['removed'])
            self.assertTrue(path.exists())
            script.unlink()
            self.assertEqual(self.store.cleanup()['removed'], [key])

    def test_snapshot_pin_and_use_survive_read_only_review(self):
        token, path = self.idle_task()
        idle.archive_task(self.store, token, apply=True)
        row, = archives.inventory(self.store, self.source)['rows']
        key = row['key']
        pins.archive_pin(self.store, self.source, key, True, 'rollback')
        idle.archive_task(self.store, token, retire=True, apply=True)
        backup = self.workspace / 'separate'
        archives.export(self.store, self.source, key, backup)
        with self.assertRaisesRegex(ValueError, 'archive_pinned'):
            archives.cleanup(self.store, self.source, key, backup, True, True)
        target = self.workspace / 'copy'
        archives.restore(self.store, self.source, key, target)
        data = pins.state(self.store, self.source)
        report = pins.review_locked(self.store, self.source, {})
        self.assertEqual(report['rows'][0]['last_use']['reference'], str(target))
        self.assertEqual(data, pins.state(self.store, self.source))
        pins.archive_pin(self.store, self.source, key, False)
        archives.restore(self.store, self.source, key, self.workspace / 'reuse')
        self.assertTrue(pins.state(self.store, self.source)[key]['pinned'])
        pins.archive_pin(self.store, self.source, key, False)
        script = self.base / 'restore.py'
        script.write_text(key, encoding='utf8')
        with self.assertRaisesRegex(ValueError, 'pin_referenced'):
            archives.cleanup(self.store, self.source, key, backup, True, True)
        script.unlink()
        self.assertTrue(archives.cleanup(self.store, self.source, key, backup, True, True)['removed'])

    def test_legacy_archive_pin_cannot_be_erased_by_local_override(self):
        item = self.start()
        token = item['id']
        root = archives.archive_home(self.store, self.source) / '20261222-0817'
        root.mkdir(parents=True)
        path = root / 'snapshot.zip'
        with zipfile.ZipFile(path, 'w') as bundle:
            import json
            bundle.writestr('task.json', json.dumps(dict(record=dict(item, pinned=True))))
        rs.write(root / 'snapshot.verified.json', dict(name='snapshot', id=token,
                                                     archive_sha256=archives.sha(path)))
        pins.archive_pin(self.store, self.source, token, True, 'legacy evidence')
        with self.assertRaisesRegex(ValueError, 'immutable_snapshot_pin'):
            pins.archive_pin(self.store, self.source, token, False)
        row, = pins.review_locked(self.store, self.source, self.store.records())['rows']
        self.assertEqual(row['reason'], 'legacy evidence')
        self.assertIn('original_present', row['blockers'])

    def test_pin_history_rechecks_nested_reference_without_faking_activity(self):
        item = self.start()
        token = item['id']
        self.store.pin(token, True)
        path = pins.registry(self.store, self.source).with_suffix('.history.json')
        source = self.base / 'other' / 'scripts' / 'run.py'
        source.parent.mkdir(parents=True)
        second = self.start()
        self.store.pin(second['id'], True)
        source.write_text(token + ' ' + second['id'], encoding='utf8')
        entry = dict(id=token, name=Path(item['path']).name, sources=['workspace:.runtime/other/scripts/run.py'])
        doc = dict(version=1, project=self.source.name, entries={'task:' + token: entry})
        rs.write(path, doc)
        records = self.store.records()
        reviewed = {r['key']: r for r in pins.review_locked(self.store, self.source, records)['rows']}
        self.assertEqual(reviewed[second['id']]['references'], [])
        row = reviewed[token]
        self.assertEqual(row['references'], [str(source)])
        self.assertEqual(row['history'], entry)
        self.assertEqual(row['last_use']['at'], records[token]['heartbeat'])
        self.assertEqual(records, self.store.records())
        with self.assertRaisesRegex(ValueError, 'pin_referenced'):
            self.store.pin(token, False)
        source.unlink()
        with self.assertRaisesRegex(ValueError, 'unresolved_pin_history'):
            self.store.pin(token, False)
        source.write_text('retired', encoding='utf8')
        self.store.pin(token, False)

    def test_pin_history_rejects_wrong_identity_and_unsafe_paths(self):
        item = self.start()
        token = item['id']
        self.store.pin(token, True)
        path = pins.registry(self.store, self.source).with_suffix('.history.json')
        for name, ref in [('wrong', 'workspace:test.py'), (Path(item['path']).name, 'workspace:../test.py')]:
            entry = dict(id=token, name=name, sources=[ref])
            rs.write(path, dict(version=1, project=self.source.name, entries={'task:' + token: entry}))
            self.assertTrue(pins.review_locked(self.store, self.source, self.store.records())['errors'])
            with self.assertRaises(ValueError):
                self.store.pin(token, False)
        self.assertTrue(self.store.records()[token]['pinned'])

    def test_unknown_pin_and_scan_failure_never_authorize_removal(self):
        item = self.start()
        records = self.store.records()
        records[item['id']]['pinned'] = True
        rs.write(self.store.index, records)
        with patch.object(pins, 'sources', side_effect=PermissionError('denied')):
            result = pins.review_locked(self.store, self.source, records)
            self.assertTrue(result['errors'])
            self.assertEqual(result['rows'][0]['decision'], 'keep')
            self.assertIn('unknown_reason', result['rows'][0]['blockers'])
            with self.assertRaises(PermissionError):
                self.store.pin(item['id'], False)
        self.assertTrue(self.store.records()[item['id']]['pinned'])

    def test_ten_runs_three_survive_per_purpose(self):
        other = self.finish('validation')
        paths = [self.finish() for _ in range(10)]
        self.assertEqual([p for p in paths if p.exists()], paths[-3:])
        self.assertTrue(other.exists())
        self.assertRegex(paths[-1].name, r'^\d{8}-010-验证-复用$')

    def test_directory_allocation_size_can_vary_without_content_change(self):
        root = Path(self.start()['path'])
        folder = root / 'empty'
        folder.mkdir()
        original = os.stat
        def varying_size(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if Path(path) != folder:
                return info
            fields = {k: getattr(info, k) for k in dir(info) if k.startswith('st_')}
            fields['st_size'] = info.st_size + 4096
            return SimpleNamespace(**fields)
        before = rs.fingerprint(root)
        with patch.object(os, 'stat', varying_size):
            self.assertEqual(rs.fingerprint(root), before)
        (folder / 'new').write_text('changed')
        self.assertNotEqual(rs.fingerprint(root), before)

    def test_quota_includes_open_work_and_warns_before_overage(self):
        old, new = self.finish(size=400), self.finish(size=400)
        active = self.start()
        self.store.limit = 1100
        report = self.store.review()['projects'][str(self.source)]
        self.assertEqual(report['pressure'], 'warning')
        (Path(active['path']) / 'data').write_bytes(b'a' * 1100)
        next_task = self.start()
        totals = next_task['cleanup']['projects'][str(self.source)]
        self.assertEqual(totals['pressure'], 'over')
        self.assertGreater(totals['excess_bytes'], 0)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists() and Path(active['path']).exists())
        self.assertEqual(self.store.records()[active['id']]['bytes'], 0)

    def idle_task(self):
        item = self.start()
        path = Path(item['path'])
        (path / 'empty').mkdir()
        (path / 'data').write_bytes(b'original')
        clock = patch.object(rs.time, 'time', return_value=item['created'] + rs.WEEK + 60)
        clock.start()
        self.addCleanup(clock.stop)
        return item['id'], path

    def test_pressure_archives_once_without_assuming_release(self):
        token, path = self.idle_task()
        self.assertEqual(self.store.review()['automatic'], [])
        self.store.limit = 1
        self.assertEqual(self.store.review()['automatic'], [dict(id=token, action='archive_only')])
        self.assertFalse(idle.archive_folder(self.store, self.store.records()[token]).exists())
        report = self.start()['cleanup']
        archive = Path(report['archives'][0]['archive'])
        self.assertTrue(path.exists() and archive.exists())
        self.assertFalse(report['removed'])
        self.assertFalse(self.store.cleanup()['archives'])
        self.assertEqual(list(archive.parent.glob('*.zip')), [archive])
        idle.release(self.store, token)
        self.assertEqual(self.store.cleanup()['removed'], [token])
        self.assertEqual(list(archive.parent.glob('*.zip')), [archive])

    def test_release_then_auto_retire_after_grace(self):
        task = self.start()
        token = task['id']
        path = Path(task['path'])
        (path / 'payload').write_bytes(b'content')
        idle.release(self.store, token)
        self.assertFalse(self.store.cleanup()['removed'])
        next_task = self.start()
        with patch.object(rs.time, 'time', return_value=task['created'] + rs.WEEK + 120):
            self.assertEqual(self.store.review()['automatic'][0]['action'], 'archive_and_retire')
            report = self.store.finish(next_task['id'])['cleanup']
        self.assertEqual(report['removed'], [token])
        self.assertFalse(path.exists())
        key = archives.inventory(self.store, self.source)['rows'][0]['key']
        target = self.workspace / 'released'
        archives.restore(self.store, self.source, key, target)
        self.assertEqual((target / 'payload').read_bytes(), b'content')
        remaining = report['projects'][str(self.source)]
        self.assertEqual(remaining['quota_bytes'], self.store.records()[next_task['id']]['bytes'])

    def test_runtime_and_cli_renewals_cancel_release(self):
        token, path = self.idle_task()
        target = path / 'Example.SC2Map'
        target.mkdir()
        idle.release(self.store, token)
        state = runtime.project_runtime(target)
        renewed = self.store.records()[token]
        self.assertNotIn('release', renewed)
        self.assertEqual(renewed['heartbeat'], rs.time.time())
        with patch.object(rs, 'write', side_effect=AssertionError('repeated write')):
            runtime.renew_task(state)
        idle.release(self.store, token)
        runtime.renew_arguments(['--target=' + str(target)])
        self.assertNotIn('release', self.store.records()[token])
        idle.release(self.store, token)
        runtime.renew_task(state / 'sc2')
        self.assertNotIn('release', self.store.records()[token])
        self.assertFalse(self.store.cleanup()['removed'])

    def test_auto_retirement_refuses_lease_pin_and_changed_bytes(self):
        token, path = self.idle_task()
        idle.release(self.store, token)
        with self.store.lease(token):
            self.assertFalse(self.store.cleanup()['removed'])
        data = path / 'data'
        before = data.stat()
        data.write_bytes(b'modified')
        os.utime(data, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertFalse(self.store.cleanup()['removed'])
        self.store.pin(token, True)
        self.assertNotIn('release', self.store.records()[token])
        self.assertFalse(self.store.cleanup()['removed'])
        self.assertTrue(path.exists())

    def test_damaged_archive_blocks_auto_retirement(self):
        token, path = self.idle_task()
        archive = Path(idle.archive_task(self.store, token, apply=True)['archive'])
        idle.release(self.store, token)
        with archive.open('ab') as stream:
            stream.write(b'damage')
        report = self.store.cleanup()
        self.assertFalse(report['removed'])
        self.assertEqual(report['skipped'][0]['reason'], 'archive_checksum_changed')
        self.assertTrue(path.exists())

    def test_no_space_preserves_released_task_and_allows_start(self):
        token, path = self.idle_task()
        idle.release(self.store, token)
        with patch.object(archives.shutil, 'disk_usage', return_value=SimpleNamespace(free=1)):
            report = self.start()['cleanup']
        self.assertIn('insufficient_archive_space', report['skipped'][0]['reason'])
        self.assertTrue(path.exists())
        self.assertIn(token, self.store.records())

    def test_identical_archives_share_payload_and_restore_separate_owners(self):
        first = self.start()
        path = Path(first['path'])
        (path / 'empty').mkdir()
        (path / 'data').write_bytes(b'original')
        second, other = self.idle_task()
        for token in (first['id'], second):
            idle.archive_task(self.store, token, apply=True)
            idle.archive_task(self.store, token, retire=True, apply=True)
        report = archives.inventory(self.store, self.source, verify=True)
        self.assertEqual((report['count'], report['payloads']), (2, 1))
        self.assertEqual(report['shared_savings'], report['zip_bytes'])
        for row in report['rows']:
            target = self.workspace / row['id']
            archives.restore(self.store, self.source, row['key'], target)
            self.assertEqual(rs.read(target / rs.OWNER), row['id'])
            self.assertTrue((target / 'empty').is_dir())
            self.assertEqual((target / 'data').read_bytes(), b'original')
            with self.assertRaises(ValueError):
                archives.restore(self.store, self.source, row['key'], target)
            backup = self.workspace / ('backup-' + row['id'])
            archives.export(self.store, self.source, row['key'], backup)
            plan = archives.cleanup(self.store, self.source, row['key'])
            self.assertFalse(plan['removed'])
            result = archives.cleanup(self.store, self.source, row['key'], backup, True, True)
            self.assertEqual(Path(row['archive']).exists(), result['shared'])
            archives.restore(self.store, self.source, row['key'], backup / 'restore', backup)
            self.assertEqual((backup / 'restore/data').read_bytes(), b'original')
        self.assertFalse(archives.inventory(self.store, self.source)['rows'])

    def test_archive_quota_preserves_source_and_reports_warning(self):
        token, path = self.idle_task()
        idle.release(self.store, token)
        with patch.object(archives, 'LIMIT', 1):
            result = self.store.cleanup()
            self.assertIn('archive_quota_exceeded', result['skipped'][0]['reason'])
            self.assertTrue(path.exists())
        idle.archive_task(self.store, token, apply=True)
        size = archives.inventory(self.store, self.source)['bytes']
        for limit, expected in [(size - 1, 'over'), (size, 'warning'), (size * 2, 'ok')]:
            with patch.object(archives, 'LIMIT', limit):
                self.assertEqual(archives.inventory(self.store, self.source)['pressure'], expected)

    def test_archive_cleanup_requires_intact_backup_and_retirement(self):
        token, path = self.idle_task()
        idle.archive_task(self.store, token, apply=True)
        row = archives.inventory(self.store, self.source)['rows'][0]
        backup = self.workspace / 'external'
        archives.export(self.store, self.source, row['key'], backup)
        with self.assertRaisesRegex(ValueError, 'registered_task'):
            archives.cleanup(self.store, self.source, row['key'], backup, True, True)
        idle.archive_task(self.store, token, retire=True, apply=True)
        with self.assertRaisesRegex(ValueError, 'confirmed_backup'):
            archives.cleanup(self.store, self.source, row['key'], backup, True)
        with self.store.lease(token), self.assertRaises(BlockingIOError):
            archives.cleanup(self.store, self.source, row['key'], backup, True, True)
        (backup / 'payload.zip').write_bytes(b'incomplete')
        with self.assertRaisesRegex(ValueError, 'backup_mismatch'):
            archives.cleanup(self.store, self.source, row['key'], backup, True, True)
        self.assertTrue(Path(row['archive']).is_file())
        unknown = Path(row['archive']).parent / 'other.zip'
        unknown.write_bytes(b'unknown')
        report = archives.inventory(self.store, self.source)
        self.assertEqual(report['untracked'], [str(unknown)])
        with self.assertRaisesRegex(ValueError, 'incomplete_archive_inventory'):
            archives.cleanup(self.store, self.source, row['key'])
        self.assertTrue(unknown.exists())

    def test_archive_restore_blocks_traversal_and_corruption(self):
        token, path = self.idle_task()
        idle.archive_task(self.store, token, apply=True)
        row = archives.inventory(self.store, self.source)['rows'][0]
        archive = Path(row['archive'])
        target = self.workspace / 'output'
        with zipfile.ZipFile(archive, 'a') as bundle:
            bundle.writestr('../escape', 'x')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            archives.restore(self.store, self.source, row['key'], target)
        receipt = Path(row['receipt'])
        rs.write(receipt, dict(rs.read(receipt), sha256=archives.sha(archive)))
        with self.assertRaisesRegex(ValueError, 'unsafe_member'):
            archives.restore(self.store, self.source, row['key'], target)
        self.assertFalse(target.exists())
        self.assertFalse((self.workspace / 'escape').exists())

    def test_failed_receipt_publication_keeps_previous_snapshot_and_allows_retry(self):
        token, path = self.idle_task()
        idle.archive_task(self.store, token, apply=True)
        before = archives.inventory(self.store, self.source, verify=True)
        target = Path(before['rows'][0]['receipt'])
        (path / 'added').write_bytes(b'new data')
        replace = os.replace

        def fail_receipt(src, dst):
            if Path(dst) == target:
                raise OSError('receipt blocked')
            return replace(src, dst)

        with patch.object(os, 'replace', side_effect=fail_receipt), self.assertRaisesRegex(
                OSError, 'receipt blocked'):
            idle.archive_task(self.store, token, apply=True)
        self.assertEqual(archives.inventory(self.store, self.source, verify=True), before)
        restored = self.workspace / 'old'
        archives.restore(self.store, self.source, before['rows'][0]['key'], restored)
        self.assertFalse((restored / 'added').exists())
        idle.archive_task(self.store, token, apply=True)
        report = archives.inventory(self.store, self.source, verify=True)
        self.assertEqual(report['count'], 2)
        self.assertFalse(report['errors'] or report['untracked'])

    def test_incremental_rename_edit_and_remove_preserves_other_restore(self):
        import runtime_file_store as objects
        first = self.start()
        a = Path(first['path'])
        (a / 'base').write_bytes(b'common')
        (a / 'data').write_bytes(b'old')
        token, b = self.idle_task()
        (b / 'renamed').write_bytes(b'common')
        (b / 'duplicate').write_bytes(b'common')
        idle.archive_task(self.store, first['id'], apply=True)
        idle.archive_task(self.store, first['id'], retire=True, apply=True)
        with patch.object(objects, 'add_file', wraps=objects.add_file) as writes:
            idle.archive_task(self.store, token, apply=True)
            self.assertEqual(writes.call_count, 1)
        idle.archive_task(self.store, token, retire=True, apply=True)
        report = archives.inventory(self.store, self.source, verify=True)
        self.assertFalse(report['errors'])
        self.assertEqual((report['file_instances'], report['unique_files']), (5, 3))
        old = next(r for r in report['rows'] if r['id'] != token)
        other = next(r for r in report['rows'] if r['id'] == token)
        backup = self.workspace / 'external'
        archives.export(self.store, self.source, old['key'], backup)
        result = archives.cleanup(self.store, self.source, old['key'], backup, True, True)
        self.assertEqual(result['unique_objects'], 1)
        target = self.workspace / 'restored'
        archives.restore(self.store, self.source, other['key'], target)
        self.assertEqual((target / 'renamed').read_bytes(), b'common')
        self.assertFalse((target / 'base').exists())
        self.assertEqual((target / 'data').read_bytes(), b'original')
        self.assertTrue((target / 'empty').is_dir())
        self.assertFalse(archives.inventory(self.store, self.source)['untracked'])

    def test_corrupt_object_blocks_retirement_and_restore(self):
        token, path = self.idle_task()
        idle.archive_task(self.store, token, apply=True)
        report = archives.inventory(self.store, self.source)
        obj = next(Path(report['root']).rglob('*.blob'))
        obj.write_bytes(b'bad')
        target = self.workspace / 'failed'
        with self.assertRaises(zipfile.BadZipFile):
            archives.restore(self.store, self.source, report['rows'][0]['key'], target)
        self.assertFalse(target.exists())
        with self.assertRaises(zipfile.BadZipFile):
            idle.archive_task(self.store, token, retire=True, apply=True)
        self.assertTrue(path.exists())
        self.assertTrue(archives.inventory(self.store, self.source, verify=True)['errors'])

    def test_publish_retries_windows_sharing_errors_and_rechecks_destination(self):
        source = self.workspace / 'stage'
        target = self.workspace / 'recovered'
        source.mkdir(parents=True)
        busy = PermissionError('busy')
        busy.winerror = 5
        with patch.object(Path, 'rename', side_effect=[busy, None]) as move:
            archives.publish_directory(source, target)
            self.assertEqual(move.call_count, 2)
        with patch.object(Path, 'rename', side_effect=busy), patch.object(
                archives.time, 'sleep', side_effect=lambda _: target.mkdir()):
            with self.assertRaisesRegex(ValueError, 'destination_appeared'):
                archives.publish_directory(source, target)
        self.assertTrue(source.is_dir() and target.is_dir())

    def test_library_switch_routes_reads_and_writes_and_preserves_legacy_files(self):
        home = archives.archive_home(self.store, self.source)
        active = home / 'active-files-v1'
        active.mkdir(parents=True)
        legacy = home / 'retained.zip'
        legacy.write_bytes(b'preserve')
        with self.assertRaisesRegex(ValueError, 'invalid_active_archive_library'):
            archives.project_folder(self.store, self.source)
        rs.write(active / 'library.json', dict(format='files-v1', project=home.name))
        token, _ = self.idle_task()
        saved = idle.archive_task(self.store, token, apply=True)
        self.assertTrue(Path(saved['archive']).is_relative_to(active))
        report = archives.inventory(self.store, self.source, verify=True)
        self.assertEqual((report['count'], report['untracked'], report['errors']), (1, [], []))
        with self.assertRaisesRegex(ValueError, 'protected_destination'):
            archives.destination_guard(self.store, self.source, home / 'backup')
        active.rename(self.workspace / 'retained-library')
        self.assertEqual(archives.project_folder(self.store, self.source), home)
        self.assertEqual(legacy.read_bytes(), b'preserve')

    def test_compact_library_is_independent_and_never_overwrites(self):
        from runtime_file_store import compact
        token, path = self.idle_task()
        idle.archive_task(self.store, token, apply=True)
        source = archives.inventory(self.store, self.source)
        library = self.workspace / 'library'
        result = compact(self.store, self.source, library)
        self.assertEqual(result['count'], 1)
        with self.assertRaises(ValueError):
            compact(self.store, self.source, library)
        target = self.workspace / 'restored'
        next(Path(source['root']).rglob('*.blob')).write_bytes(b'corrupt')
        archives.restore(self.store, self.source, source['rows'][0]['key'], target, library=library)
        self.assertEqual((target / 'data').read_bytes(), b'original')

    def test_archive_keeps_old_snapshot_when_task_changes(self):
        token, path = self.idle_task()
        first = idle.archive_task(self.store, token, apply=True)
        (path / 'data').write_bytes(b'new')
        second = idle.archive_task(self.store, token, apply=True)
        self.assertNotEqual(first['archive'], second['archive'])
        report = archives.inventory(self.store, self.source, verify=True)
        self.assertEqual((report['count'], report['payloads']), (2, 2))
        for row in report['rows']:
            target = self.workspace / row['key']
            archives.restore(self.store, self.source, row['key'], target)
            expected = b'original' if row['archive'] == first['archive'] else b'new'
            self.assertEqual((target / 'data').read_bytes(), expected)

    def test_restore_pre_shared_zip_with_owner(self):
        token, path = self.idle_task()
        item = self.store.records()[token]
        folder = idle.archive_folder(self.store, item)
        folder.mkdir(parents=True)
        version = 'a' * 32
        archive = folder / (version + '.zip')
        with zipfile.ZipFile(archive, 'x') as bundle:
            for member, name in idle.members(path):
                bundle.write(member, name)
        rs.write(folder / 'verified.json', dict(item=item, version=version,
                 snapshot=idle.idle_snapshot(self.store, item, rs.time.time()), sha256=archives.sha(archive)))
        key = token + '-' + version
        target = self.workspace / 'old-version'
        archives.restore(self.store, self.source, key, target)
        self.assertEqual((target / 'data').read_bytes(), b'original')
        self.assertEqual(rs.read(target / rs.OWNER), token)

    def test_idle_is_advisory_and_heartbeat_resets_it(self):
        token, path = self.idle_task()
        self.store.limit = 1
        report = self.store.cleanup()
        self.assertEqual(report['projects'][str(self.source)]['idle_review'], [token])
        self.assertTrue(path.exists())
        idle.heartbeat(self.store, token)
        self.assertFalse(self.store.review()['rows'][0].get('idle_review'))
        with self.assertRaisesRegex(ValueError, 'recent_activity'):
            idle.archive_task(self.store, token, apply=True)

    def test_idle_archive_restore_and_explicit_retirement(self):
        token, path = self.idle_task()
        preview = idle.archive_task(self.store, token)
        self.assertFalse(Path(preview['destination']).exists())
        with self.assertRaisesRegex(ValueError, 'verified_archive_required'):
            idle.archive_task(self.store, token, retire=True, apply=True)
        saved = idle.archive_task(self.store, token, apply=True)
        self.assertEqual(idle.archive_task(self.store, token, apply=True), saved)
        target = self.workspace / 'restored'
        key = archives.inventory(self.store, self.source)['rows'][0]['key']
        archives.restore(self.store, self.source, key, target)
        self.assertEqual((target / 'data').read_bytes(), b'original')
        self.assertTrue((target / 'empty').is_dir())
        self.assertFalse(idle.archive_task(self.store, token, retire=True)['removed'])
        self.assertTrue(path.exists())
        self.assertTrue(idle.archive_task(self.store, token, retire=True, apply=True)['removed'])
        self.assertFalse(path.exists())
        self.assertNotIn(token, self.store.records())
        self.assertTrue(Path(saved['archive']).exists())

    def test_archive_damage_prevents_retirement(self):
        token, path = self.idle_task()
        archive = Path(idle.archive_task(self.store, token, apply=True)['archive'])
        with archive.open('ab') as stream:
            stream.write(b'changed')
        with self.assertRaisesRegex(ValueError, 'archive_checksum_changed'):
            idle.archive_task(self.store, token, retire=True, apply=True)
        self.assertTrue(path.exists())
        self.assertIn(token, self.store.records())

    def test_idle_lease_pin_and_content_recheck(self):
        token, path = self.idle_task()
        idle.archive_task(self.store, token, apply=True)
        with self.store.lease(token), self.assertRaises(BlockingIOError):
            idle.archive_task(self.store, token, retire=True, apply=True)
        data = path / 'data'
        before = data.stat()
        data.write_bytes(b'modified')
        os.utime(data, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaises(ValueError):
            idle.archive_task(self.store, token, retire=True, apply=True)
        self.store.pin(token, True)
        with self.assertRaisesRegex(ValueError, 'protected_task'):
            idle.archive_task(self.store, token, retire=True, apply=True)
        self.assertEqual(data.read_bytes(), b'modified')

    def test_default_project_quota_boundary(self):
        limit = 32 * 1024**3
        self.assertEqual(self.store.limit, limit)
        for excess in (0, 1):
            rows = [dict(project='test', purpose='validation', status='success',
                         finished=i, bytes=size, remove=False)
                    for i, size in enumerate((1, limit - 1 + excess))]
            totals = rs.decide(rows)['test']
            self.assertEqual([row['remove'] for row in rows], [bool(excess), False])
            self.assertEqual(totals['projected_bytes'], limit)

    def test_combined_quota_keeps_one_and_reports_overflow(self):
        first = self.finish('validation')
        second = self.finish()
        third = self.finish('validation')
        self.store.limit = 1
        plan = self.store.review()
        self.assertEqual([r['path'] for r in plan['rows'] if r['remove']], [str(first)])
        self.assertTrue(first.exists())
        result = self.store.cleanup()
        self.assertFalse(first.exists())
        self.assertTrue(second.exists() and third.exists())
        self.assertTrue(result['projects'][str(self.source)]['over_limit'])

    def test_skipped_quota_candidate_is_still_counted(self):
        first = self.finish(size=512)
        second = self.finish(size=512)
        (first / 'copy').write_bytes(b'changed' * 200)
        self.store.limit = 700
        result = self.store.cleanup()
        self.assertFalse(result['removed'])
        self.assertEqual(result['skipped'][0]['reason'], 'changed')
        self.assertTrue(first.exists() and second.exists())
        totals = result['projects'][str(self.source)]
        self.assertTrue(totals['over_limit'])
        self.assertEqual(totals['projected_bytes'], sum(r['bytes'] for r in self.store.records().values()))

    def test_usage_counts_active_and_changed_files_without_adopting_them(self):
        first = self.finish(size=2)
        (first / 'copy').write_bytes(b'x' * 1000)
        active = self.start()
        (Path(active['path']) / 'work').write_bytes(b'y' * 900)
        self.store.limit = 1500
        records = self.store.records()
        result = self.store.usage(records, inventory(self.workspace, {first, Path(active['path'])})['rows'])
        totals = result['projects'][str(self.source)]
        self.assertTrue(totals['measured_over_limit'])
        self.assertGreaterEqual(totals['measured_bytes'], 1900)
        self.assertFalse(totals['measurement_incomplete'])
        self.assertEqual(result['eligible_bytes'], 0)
        missing = self.store.usage(records, [])['projects'][str(self.source)]
        self.assertTrue(missing['measurement_incomplete'])
        self.assertIsNone(missing['measured_over_limit'])
        self.assertEqual(records, self.store.records())

    def test_failure_expires_after_one_week_pin_and_active_survive(self):
        item = self.start()
        active = self.start()
        self.store.finish(item['id'], failed=True)
        self.assertFalse(self.store.cleanup()['removed'])
        self.store.pin(item['id'], True)
        with patch.object(rs.time, 'time', return_value=item['created'] + rs.WEEK + 60):
            self.assertFalse(self.store.cleanup()['removed'])
            self.store.pin(item['id'], False)
            self.assertEqual(self.store.cleanup()['removed'], [item['id']])
            self.assertTrue(Path(active['path']).exists())

    def test_parallel_allocation_and_crashed_task_remain_isolated(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            active = list(pool.map(lambda _: self.start(), range(8)))
        self.assertEqual(len({r['path'] for r in active}), 8)
        self.assertFalse(rs.Store(self.base).cleanup()['removed'])
        self.assertEqual(len(self.store.records()), 8)

    def test_changed_unknown_recovery_and_ownership(self):
        legacy = self.base / 'integration-tests-legacy'
        legacy.mkdir(parents=True)
        changed = self.finish()
        (changed / 'copy').write_bytes(b'edited')
        protected = self.start()
        (Path(protected['path']) / 'changes').mkdir()
        self.store.finish(protected['id'])
        foreign = self.finish()
        (foreign / rs.OWNER).write_text('"other"')
        for _ in range(5):
            self.finish()
        for path in (legacy, changed, Path(protected['path']), foreign):
            self.assertTrue(path.exists())
        report = inventory(self.workspace, set())
        self.assertEqual(report['historical_auto_delete_bytes'], 0)
        self.assertIn(str(legacy), [r['path'] for r in report['rows']])

    def test_link_and_hardlink_rejected(self):
        path = self.finish()
        existing = self.source / 'original'
        existing.write_text('source')
        os.link(existing, path / 'alias')
        with self.assertRaisesRegex(ValueError, 'hardlinked_member'):
            rs.fingerprint(path)
        (path / 'alias').unlink()
        try:
            (path / 'alias').symlink_to(self.source, target_is_directory=True)
        except OSError:
            self.skipTest('No symlink permission')
        with self.assertRaisesRegex(ValueError, 'linked_member'):
            rs.fingerprint(path)
        self.assertEqual(existing.read_text(), 'source')

    def test_leased_copy_is_skipped_and_then_retried(self):
        item = self.start()
        self.store.finish(item['id'])
        with self.store.lease(item['id']):
            for _ in range(3):
                self.finish()
            self.assertTrue(self.store.cleanup()['skipped'])
        self.assertEqual(self.store.cleanup()['removed'], [item['id']])

    def test_task_runtime_routing_and_retirement(self):
        task = self.start()
        path = Path(task['path'])
        stage = path / 'Example.SC2Map'
        stage.mkdir()
        state = runtime.project_runtime(stage) / 'sc2'
        self.assertTrue(state.is_relative_to(path))
        state.mkdir(parents=True)
        routing = runtime.runtime_base() / 'sc2/routing.json'
        rs.write(routing, {'project_id:one': str(state), 'other': str(self.source)})
        self.store.finish(task['id'])
        for _ in range(3):
            self.finish()
        self.assertFalse(path.exists())
        self.assertEqual(rs.read(routing), {'other': str(self.source)})

    def test_nested_build_reuse_shares_parent_lifetime(self):
        task = self.start()
        stage = Path(task['path']) / 'Example.SC2Map'
        stage.mkdir()
        folder = runtime.project_runtime(stage) / 'galaxy-builds' / ('a' * 32)
        manifest = {'entry': 'main', 'files': {'main': 'code'}, 'inputs': {'entry': 'one'}}
        with rs.output_directory(stage, folder):
            rs.write(folder / 'manifest.json', manifest)
            (folder / 'AgentGenerated.galaxy').write_text('code')
        self.assertEqual(rs.matching_build(stage, folder.parent, manifest), folder)
        self.assertIsNone(rs.matching_build(stage, folder.parent, dict(manifest, inputs={})))
        self.assertEqual(len(self.store.records()), 1)

    def test_integration_success_is_ephemeral(self):
        test = self.store.start('pytest', 'integration-tests')
        cache = Path(test['path']) / 'manifest.json'
        cache.write_text('immutable fixture')
        cache.chmod(stat.S_IREAD)
        self.store.finish(test['id'])
        self.assertFalse(Path(test['path']).exists())

    @unittest.skipUnless(os.name == 'nt', 'Windows read-only files')
    def test_readonly_normal_task_stops_before_any_removal(self):
        first = self.finish()
        (first / 'copy').chmod(stat.S_IREAD)
        self.addCleanup((first / 'copy').chmod, stat.S_IWRITE)
        with self.assertRaisesRegex(ValueError, 'protected_readonly_member'):
            rs.check_available(first)
        self.assertTrue((first / rs.OWNER).exists())

    def test_pytest_current_link_is_removed_without_following(self):
        test = self.store.start('pytest', 'integration-tests')
        target = self.source / 'proof.txt'
        target.write_text('keep')
        try:
            (Path(test['path']) / 'test_namecurrent').symlink_to(self.source, target_is_directory=True)
        except OSError:
            self.skipTest('No symlink permission')
        self.store.finish(test['id'])
        self.assertFalse(Path(test['path']).exists())
        self.assertEqual(target.read_text(), 'keep')

    @unittest.skipUnless(os.name == 'nt', 'Windows junction fixture')
    def test_windows_junction_only_disposable_in_pytest(self):
        import _winapi
        target = self.source / 'untouched'
        target.write_text('keep')
        normal = self.start()
        fixture = self.store.start('pytest', 'integration-tests')
        for item in (normal, fixture):
            _winapi.CreateJunction(str(self.source), str(Path(item['path']) / 'alias.SC2Map'))
            self.store.finish(item['id'])
        self.assertTrue((Path(normal['path']) / 'alias.SC2Map').is_junction())
        self.assertEqual(self.store.records()[normal['id']]['protected'], 'linked_member')
        self.assertFalse(Path(fixture['path']).exists())
        self.assertEqual(target.read_text(), 'keep')

    def test_service_outputs_share_project_quota_and_leave_history(self):
        os.environ['SC2_AGENT_RUNTIME_ROOT'] = str(self.base)
        state = runtime.project_runtime(self.source) / 'sc2'
        history = state / 'trigger-author' / ('e' * 32)
        history.mkdir(parents=True)
        for purpose in ('trigger-author', 'test-runs'):
            for i in range(4):
                with rs.output_directory(self.source, state / purpose / f'{i:032x}'):
                    pass
            self.assertFalse((state / purpose / ('0' * 32)).exists())
        self.assertEqual(len(self.store.records()), 6)
        self.assertTrue(history.exists())

    def test_replaced_owner_does_not_authorize_historical_path(self):
        task = self.start()
        self.store.finish(task['id'])
        fake = self.workspace / 'artifacts' / 'historical'
        fake.mkdir(parents=True)
        rs.write(fake / rs.OWNER, task['id'])
        records = self.store.records()
        records[task['id']]['path'] = str(fake)
        rs.write(self.store.index, records)
        for _ in range(3):
            self.finish()
        self.assertTrue(fake.exists())
        self.assertEqual(self.store.cleanup()['skipped'][0]['reason'], 'invalid_task_path')

    @unittest.skipUnless(os.name == 'nt', 'Win32 delete-sharing semantics')
    def test_open_member_prevents_partial_cleanup(self):
        first = self.finish()
        with (first / 'copy').open('rb'):
            for _ in range(3):
                self.finish()
            self.assertTrue((first / rs.OWNER).exists())
            self.assertTrue((first / 'copy').exists())
        self.store.cleanup()
        self.assertFalse(first.exists())

    def test_probe_releases_only_verified_assembly_after_terminal_state(self):
        os.environ['SC2_AGENT_RUNTIME_ROOT'] = str(self.base)
        area = runtime.project_runtime(self.source) / 'galaxy-runtime' / ('b' * 12)
        with rs.output_directory(self.source, area, build_id='a' * 32, defer=True):
            (area / 'assembly').mkdir()
            archive = area / 'test.SC2Map'
            archive.write_bytes(b'validated')
        self.assertFalse(self.store.cleanup()['removed'])
        self.assertTrue((area / 'assembly').exists())
        rs.finish_package(self.source, archive, True, snapshot_matches=True)
        self.assertFalse((area / 'assembly').exists())
        self.assertEqual(archive.read_bytes(), b'validated')
        self.assertEqual(next(iter(self.store.records().values()))['status'], 'success')

    def test_foreign_assembly_is_never_adopted(self):
        os.environ['SC2_AGENT_RUNTIME_ROOT'] = str(self.base)
        area = runtime.project_runtime(self.source) / 'galaxy-runtime' / ('c' * 12)
        (area / 'assembly').mkdir(parents=True)
        rs.finish_package(self.source, area / 'test.SC2Map', True, snapshot_matches=True)
        self.assertTrue((area / 'assembly').exists())
        self.assertFalse(self.store.records())

    def test_only_identical_complete_build_can_be_reused(self):
        os.environ['SC2_AGENT_RUNTIME_ROOT'] = str(self.base)
        root = runtime.project_runtime(self.source) / 'galaxy-builds'
        manifest = {'entry': 'main', 'files': {'main': 'ok\n'}, 'inputs': {'entry': 'abc'}}
        path = root / ('a' * 32)
        with rs.output_directory(self.source, path):
            rs.write(path / 'manifest.json', manifest)
            (path / 'AgentGenerated.galaxy').write_text('ok\n')
        with rs.use_build(self.source, path):
            rs.write(path / 'check.json', {'status': 'checked'})
        self.assertEqual(rs.matching_build(self.source, root, manifest), path)
        for key in ('inputs', 'capability_fingerprint', 'runtime_marker'):
            self.assertIsNone(rs.matching_build(self.source, root, dict(manifest, **{key: 'new'})))
        (path / 'AgentGenerated.galaxy').write_text('changed')
        self.assertIsNone(rs.matching_build(self.source, root, manifest))

    def test_quota_and_package_dependencies_across_roots(self):
        os.environ['SC2_AGENT_RUNTIME_ROOT'] = str(self.base)
        runtime_dir = runtime.project_runtime(self.source)
        build = runtime_dir / 'galaxy-builds' / ('a' * 32)
        with rs.output_directory(self.source, build):
            (build / 'metadata').write_text('test')
        with rs.output_directory(self.source, runtime_dir / 'galaxy-runtime' / ('b' * 12),
                                 build_id=build.name, defer=True):
            pass
        for i in range(5):
            with rs.output_directory(self.source, build.parent / f'{i:032x}'):
                pass
        self.assertTrue(build.exists())
        self.assertEqual(len(self.store.records()), 5)
        self.assertFalse((build.parent / ('0' * 32)).exists())


if __name__ == '__main__':
    unittest.main()
