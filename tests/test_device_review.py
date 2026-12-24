"""Review choices bind to one card and never infer NAS deletions or overwrite ROMs."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import yaml

from core.device_review import context, load_state, run_review, sync_exclusions
from core.device_reconcile import rom_digest
from core.workflows import sync_device
from romcurator import main


class DeviceReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.nas = self.root / 'nas/gba'
        self.device = self.root / 'card'
        self.card = self.device / 'gba'
        self.nas.mkdir(parents=True); self.card.mkdir(parents=True)
        self.zip(self.nas / 'Game.zip', b'game payload')
        self.zip(self.nas / 'Different.zip', b'NAS variant')
        self.zip(self.card / 'Different.zip', b'card variant')
        self.zip(self.card / 'Variant.zip', b'other game')
        self.zip(self.nas / 'Variant (Rev 1).zip', b'revision')
        self.nas_xml = '<gameList>' + ''.join('<game><path>./'+k+'</path><name>'+k+'</name></game>' for k in ('Game.zip','Different.zip','Variant (Rev 1).zip')) + '</gameList>'
        self.card_xml = '<gameList>' + ''.join('<game><path>./'+k+'</path><name>'+k+'</name><favorite>true</favorite><playcount>3</playcount></game>' for k in ('Game.zip','Missing.zip','Different.zip','Variant.zip')) + '</gameList>'
        (self.nas/'gamelist.xml').write_text(self.nas_xml)
        (self.card/'gamelist.xml').write_text(self.card_xml)
        mappings=self.root/'mappings';(mappings/'layouts').mkdir(parents=True)
        (mappings/'systems.yaml').write_text('gba: {nas: gba}\n')
        (mappings/'layouts/unofficialos.yaml').write_text('gba: [gba]\n')
        profiles=self.root/'profiles';profiles.mkdir()
        (profiles/'handheld.yaml').write_text('name: handheld\ntarget: unofficialos\ninclude_systems: [gba]\n')
        excluded=self.root/'excluded.yaml';excluded.write_text('media: [xml, png, mp4, pdf]\n')
        self.config={'_config_dir':str(self.root),'paths':{'roms':str(self.nas.parent),
                     'database':str(self.root/'inventory.sqlite'),'exports':str(self.root/'exports'),
                     'reports':str(self.root/'reports'),'mappings':str(mappings/'systems.yaml'),
                     'profiles':str(profiles)},'scan':{'excluded_extensions':str(excluded)}}
        self.source=self.root/'reconciliation.json'
        self.source.write_text(json.dumps({'mode':'gba-bootstrap-import','profile':'handheld',
             'nas_root':str(self.nas),'device_root':str(self.card),'conflicts':[{'game':'Different.zip','field':'ROM'}],
             'unmatched':[{'game':'Game.zip','reason':'device ROM missing; no deletion inferred'},
                          {'game':'Missing.zip','reason':'device ROM missing; no deletion inferred'},
                          {'game':'Variant.zip','reason':'no unique exact path/stem NAS association'}]}))
        self.identity={'filesystem_uuid':'test-card','roms_relative':'roms'}
        self.mock_identity=patch('core.device_review.device_identity',side_effect=lambda root:dict(self.identity))
        self.mock_identity.start();self.addCleanup(self.mock_identity.stop)

    def zip(self,path,payload):
        with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('Game.gba',payload)

    def snapshot(self,root):
        return {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file()}

    def review(self,name='review.json'):
        path=self.root/name
        with redirect_stdout(io.StringIO()):
            result=run_review(self.config,'handheld',dest=str(self.device),from_report=str(self.source),output=str(path))
        return result,path

    def apply(self,path,name='applied.json'):
        with redirect_stdout(io.StringIO()):
            return run_review(self.config,'handheld',dest=str(self.device),review_path=str(path),
                              output=str(self.root/name),execute=True)

    def choose(self,path,choices):
        value=json.loads(path.read_text())
        for row in value['items']:
            row['decision']=choices.get(row['device_path'],'undecided')
        path.write_text(json.dumps(value))

    def test_preview_is_read_only_and_all_items_undecided(self):
        nas=self.snapshot(self.nas);card=self.snapshot(self.card)
        review,path=self.review()
        self.assertEqual(len(review['items']),4)
        self.assertTrue(all(x['decision']=='undecided' for x in review['items']))
        rows={x['device_path']:x for x in review['items']}
        self.assertIn('restore',rows['Game.zip']['allowed'])
        self.assertNotIn('restore',rows['Missing.zip']['allowed'])
        self.assertNotIn('restore',rows['Different.zip']['allowed'])
        self.assertIn('keep-device',rows['Variant.zip']['allowed'])
        self.assertNotIn('keep-both',rows['Variant.zip']['allowed'])
        self.assertEqual(self.snapshot(self.nas),nas);self.assertEqual(self.snapshot(self.card),card)
        self.assertFalse((self.root/'exports').exists())
        self.assertEqual(path.stat().st_mode & 0o777,0o600)

    def test_restore_keep_off_and_keep_both_preserve_all_existing_files(self):
        nas=self.snapshot(self.nas);card=self.snapshot(self.card)
        _,path=self.review()
        self.choose(path,{'Game.zip':'restore','Missing.zip':'keep-off','Different.zip':'keep-both'})
        result=self.apply(path)
        self.assertEqual(result['status'],'complete');self.assertEqual(len(result['applied']),3)
        self.assertEqual(rom_digest(self.card/'Game.zip'),rom_digest(self.nas/'Game.zip'))
        for k,v in card.items():self.assertEqual((self.card/k).read_bytes(),v)
        self.assertEqual(self.snapshot(self.nas),nas)
        state,file=load_state(self.config,'handheld',self.identity,self.nas.parent)
        self.assertIn('gba/Missing.zip',state['exclusions'])
        self.assertIn('gba/Game.zip',state['restored'])
        self.assertEqual(file.stat().st_mode & 0o777,0o600)
        with self.assertRaises(ValueError):self.apply(path,'retry.json')

    def test_exclusion_applies_to_this_card_and_restore_undoes_it(self):
        _,path=self.review();self.choose(path,{'Game.zip':'keep-off'});self.apply(path)
        self.assertEqual(sync_exclusions(self.config,'handheld',str(self.device),self.nas.parent,enforce_review=False),{'gba/Game.zip'})
        self.identity['filesystem_uuid']='other-card'
        self.assertEqual(sync_exclusions(self.config,'handheld',str(self.device),self.nas.parent,enforce_review=False),set())
        self.identity['filesystem_uuid']='test-card'
        _,fresh=self.review('second.json');self.choose(fresh,{'Game.zip':'restore'});self.apply(fresh,'second-applied.json')
        self.assertEqual(sync_exclusions(self.config,'handheld',str(self.device),self.nas.parent,enforce_review=False),set())

    def test_include_clears_exclusion_without_copying(self):
        _,path=self.review();self.choose(path,{'Game.zip':'keep-off'});self.apply(path)
        _,path=self.review('include.json');self.choose(path,{'Game.zip':'include'});self.apply(path,'included.json')
        self.assertFalse((self.card/'Game.zip').exists())
        self.assertEqual(sync_exclusions(self.config,'handheld',str(self.device),self.nas.parent,enforce_review=False),set())

    def test_undecided_execute_creates_no_state_or_roms(self):
        _,path=self.review();result=self.apply(path)
        self.assertEqual(result['applied'],[]);self.assertFalse((self.root/'exports').exists())
        self.assertFalse((self.card/'Game.zip').exists())

    def test_saved_review_survives_original_report_removal(self):
        _,path=self.review();self.choose(path,{'Game.zip':'restore'})
        self.source.unlink()
        result=self.apply(path)
        self.assertEqual(result['status'],'complete')
        self.assertTrue((self.card/'Game.zip').is_file())

    def test_an_applied_review_can_start_fresh_after_source_report_is_gone(self):
        _,path=self.review();self.choose(path,{'Game.zip':'restore'});self.apply(path)
        self.source.unlink()
        with redirect_stdout(io.StringIO()):
            fresh=run_review(self.config,'handheld',dest=str(self.device),review_path=str(self.root/'applied.json'),
                             output=str(self.root/'resumed.json'))
        self.assertNotIn('Game.zip',[x['device_path'] for x in fresh['items']])
        self.assertTrue(all(x['decision']=='undecided' for x in fresh['items']))
        with self.assertRaises(ValueError):self.apply(self.root/'applied.json','replayed.json')

    def test_same_uuid_can_freshen_a_review_at_a_new_mountpoint(self):
        _,path=self.review();self.choose(path,{'Game.zip':'restore'})
        moved=self.root/'new-mount';self.device.rename(moved)
        with redirect_stdout(io.StringIO()):
            result=run_review(self.config,'handheld',dest=str(moved),review_path=str(path),
                              output=str(self.root/'moved-review.json'))
        self.assertEqual(result['device_root'],str(moved))
        self.assertTrue(all(x['decision']=='undecided' for x in result['items']))
        self.assertFalse((moved/'gba/Game.zip').exists())

    def test_interactive_decisions_save_without_applying(self):
        with redirect_stdout(io.StringIO()),patch('builtins.input',side_effect=['r','k','q']):
            result=run_review(self.config,'handheld',dest=str(self.device),from_report=str(self.source),
                              output=str(self.root/'interactive.json'),interactive=True)
        self.assertEqual([x['decision'] for x in result['items'][:2]],['restore','keep-off'])
        self.assertFalse((self.card/'Game.zip').exists())
        self.assertFalse((self.root/'exports').exists())

    def test_uuid_binding_is_independent_of_mountpoint_including_bind_mounts(self):
        self.mock_identity.stop()
        from core.device_review import device_identity
        first={'filesystems':[{'uuid':'same-card','target':str(self.device),'fsroot':'/'}]}
        second={'filesystems':[{'uuid':'same-card','target':str(self.card),'fsroot':'/gba'}]}
        with patch('core.device_review.subprocess.run',return_value=type('Result',(),{'stdout':json.dumps(first)})()):
            one=device_identity(self.card)
        with patch('core.device_review.subprocess.run',return_value=type('Result',(),{'stdout':json.dumps(second)})()):
            two=device_identity(self.card)
        self.assertEqual(one,two)
        with patch('core.device_review.subprocess.run',return_value=type('Result',(),{'stdout':'{"filesystems":[{"uuid":null}]}'})()),self.assertRaises(ValueError):
            device_identity(self.card)

    def test_stale_rom_xml_identity_or_evidence_is_rejected(self):
        _,path=self.review();self.choose(path,{'Game.zip':'restore'})
        original=json.loads(path.read_text())
        broken=json.loads(path.read_text());broken['items'][0]['nas_path']='../escape.zip';path.write_text(json.dumps(broken))
        with self.assertRaises(ValueError):self.apply(path)
        path.write_text(json.dumps(original))
        self.identity['filesystem_uuid']='different-card'
        with self.assertRaises(ValueError):self.apply(path)
        self.identity['filesystem_uuid']='test-card'
        self.zip(self.nas/'Game.zip',b'changed')
        with self.assertRaises(ValueError):self.apply(path)
        self.assertFalse((self.card/'Game.zip').exists())
        _,path=self.review('new.json');self.choose(path,{'Game.zip':'restore'})
        (self.card/'gamelist.xml').write_text(self.card_xml.replace('true','false'))
        with self.assertRaises(ValueError):self.apply(path)

    def test_existing_card_file_and_publication_race_are_never_overwritten(self):
        _,path=self.review();self.choose(path,{'Game.zip':'restore'})
        def race(source,destination):
            Path(destination).write_bytes(b'created concurrently')
            raise FileExistsError(str(destination))
        with patch('core.device_review.os.link',side_effect=race),self.assertRaises(FileExistsError):
            self.apply(path)
        self.assertEqual((self.card/'Game.zip').read_bytes(),b'created concurrently')
        result=json.loads((self.root/'applied.json').read_text())
        self.assertEqual(result['status'],'failed');self.assertEqual(result['applied'],[])
        self.assertFalse(list(self.card.glob('.restore-*')))

    def test_card_change_after_staging_prevents_publication(self):
        _,path=self.review();self.choose(path,{'Game.zip':'restore'})
        changed={'filesystem_uuid':'another-card','roms_relative':'roms'}
        with patch('core.device_review.device_identity',side_effect=[dict(self.identity),dict(self.identity),changed]),self.assertRaises(ValueError):
            self.apply(path)
        self.assertFalse((self.card/'Game.zip').exists())
        self.assertFalse(list(self.card.glob('.restore-*')))

    def test_partial_restore_failure_retains_receipt_and_blocks_outgoing_sync(self):
        (self.nas/'Missing.zip').write_bytes(b'bad archive')
        (self.nas/'gamelist.xml').write_text(self.nas_xml.replace('</gameList>','<game><path>./Missing.zip</path></game></gameList>'))
        _,path=self.review();self.choose(path,{'Game.zip':'restore','Missing.zip':'restore'})
        with self.assertRaises(ValueError):self.apply(path)
        result=json.loads((self.root/'applied.json').read_text())
        self.assertEqual(result['status'],'failed')
        self.assertEqual([x['device_path'] for x in result['applied']],['Game.zip'])
        self.assertTrue((self.card/'Game.zip').is_file())
        self.assertFalse((self.card/'Missing.zip').exists())
        state,_=load_state(self.config,'handheld',self.identity,self.nas.parent)
        self.assertIn('gba/Game.zip',state['restored'])
        self.assertTrue(any(x['device_path']=='Missing.zip' for x in state['pending_review']))
        with self.assertRaises(ValueError):sync_exclusions(self.config,'handheld',str(self.device),self.nas.parent)

    def test_concurrent_state_change_or_lock_is_refused(self):
        _,path=self.review();self.choose(path,{'Game.zip':'keep-off'});self.apply(path)
        _,path=self.review('fresh.json');self.choose(path,{'Missing.zip':'keep-off'})
        state,file=load_state(self.config,'handheld',self.identity,self.nas.parent)
        state['exclusions']['gba/Another.zip']={'device_path':'Another.zip'}
        file.write_text(json.dumps(state))
        with self.assertRaises(ValueError):self.apply(path,'stale-state.json')
        _,path=self.review('locked.json');self.choose(path,{'Missing.zip':'keep-off'})
        with patch('core.device_review.fcntl.flock',side_effect=BlockingIOError),self.assertRaisesRegex(ValueError,'Another review'):
            self.apply(path,'locked-applied.json')

    def test_corrupt_source_and_insufficient_space_fail_without_restore(self):
        (self.nas/'Game.zip').write_bytes(b'bad zip')
        _,path=self.review();self.choose(path,{'Game.zip':'restore'})
        with self.assertRaises(ValueError):self.apply(path)
        self.assertFalse((self.card/'Game.zip').exists())
        self.zip(self.nas/'Game.zip',b'valid')
        _,path=self.review('space.json');self.choose(path,{'Game.zip':'restore'})
        with patch('core.device_review.shutil.disk_usage',return_value=type('Space',(),{'free':0})()),self.assertRaises(ValueError):
            self.apply(path,'space-applied.json')
        self.assertFalse((self.card/'Game.zip').exists())

    def test_paths_output_and_action_guards(self):
        _,path=self.review()
        self.choose(path,{'Missing.zip':'restore'})
        with self.assertRaises(ValueError):self.apply(path)
        with self.assertRaises(ValueError):self.review()
        with self.assertRaises(ValueError):
            run_review(self.config,'handheld',dest=str(self.device),from_report=str(self.source),output=str(self.nas/'bad.json'))
        (self.card/'Escape.zip').symlink_to(self.nas/'Game.zip')
        (self.card/'gamelist.xml').write_text(self.card_xml.replace('Variant.zip','Escape.zip'))
        with self.assertRaises(ValueError):self.review('escape.json')

    def test_cli_and_menu_review_do_not_call_outgoing_sync(self):
        config=self.root/'config.yaml';config.write_text(yaml.safe_dump(self.config))
        output=self.root/'cli.json'
        with redirect_stdout(io.StringIO()),patch('core.workflows.sync_device') as outgoing:
            result=main(['--config',str(config),'device','review','handheld','--systems','gba','--dest',str(self.device),
                         '--from-report',str(self.source),'--output',str(output)])
        self.assertEqual(result,0);outgoing.assert_not_called()
        from core.menu import run_menu
        class Terminal(io.StringIO):
            def isatty(self):return True
        with patch('sys.stdin.isatty',return_value=True),redirect_stdout(Terminal()), \
             patch('core.menu.show_status'),patch('builtins.input',side_effect=['4','handheld','3',str(self.device),str(output),'q','0']), \
             patch('core.menu.sync_device') as outgoing:
            self.assertEqual(run_menu(self.config),0)
        outgoing.assert_not_called()

    def test_normal_sync_refuses_pending_games_or_preserved_variants(self):
        _,path=self.review();self.choose(path,{'Game.zip':'keep-off','Different.zip':'keep-both'});self.apply(path)
        with self.assertRaisesRegex(ValueError,'unresolved games or preserved variants'):
            sync_exclusions(self.config,'handheld',str(self.device),self.nas.parent)
        self.assertEqual(sync_exclusions(self.config,'handheld',str(self.device),self.nas.parent,systems=['snes']),set())
        with redirect_stdout(io.StringIO()),self.assertRaises(ValueError):
            sync_device(self.config,'handheld',['gba'],dest=str(self.device))
        self.assertFalse((self.root/'inventory.sqlite').exists())
        self.assertFalse((self.card/'Game.zip').exists())

    def test_normal_sync_filters_kept_off_rom_before_frontend_generation(self):
        # Simulate a fresh report after resolving the two pre-existing variants.
        self.zip(self.card/'Different.zip',b'NAS variant')
        (self.card/'gamelist.xml').write_text(self.card_xml.replace('<game><path>./Variant.zip</path><name>Variant.zip</name><favorite>true</favorite><playcount>3</playcount></game>',''))
        report=json.loads(self.source.read_text());report['conflicts']=[];report['unmatched']=[]
        self.source.write_text(json.dumps(report))
        _,path=self.review();self.choose(path,{'Game.zip':'keep-off','Missing.zip':'keep-off'});self.apply(path)
        captured=[]
        with redirect_stdout(io.StringIO()),patch('core.workflows._transfer_roms',side_effect=lambda plan,*a,**kw:captured.extend(plan.items)), \
             patch('core.workflows._copy_frontend'),patch('core.workflows.shutil.which',return_value='/usr/bin/rsync'):
            self.assertTrue(sync_device(self.config,'handheld',['gba'],dest=str(self.device)))
        self.assertTrue(captured)
        self.assertNotIn('Game.zip',[x.source.name for x in captured])
        self.assertFalse((self.card/'Game.zip').exists())
        self.assertFalse((self.root/'inventory.sqlite').exists())


if __name__=='__main__':unittest.main()
