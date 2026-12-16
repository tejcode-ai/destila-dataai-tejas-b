"""Run with python -m unittest -v against the supplied private fixture."""
import json,sqlite3,tempfile,unittest,os
from unittest.mock import patch,MagicMock
from pathlib import Path
import ask,ingest
from planner import Evidence,extract_date

class System(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.folder=Path(cls.tmp.name)
        cls.db=sqlite3.connect(cls.folder/'test.db')
        cls.db.row_factory=sqlite3.Row
        ingest.ingest(cls.db,ingest.ROOT)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp.cleanup()

    def result(self,q):
        return ask.answer(q,self.db,offline=True)

    def test_idempotent(self):
        self.assertEqual(ingest.ingest(self.db,ingest.ROOT),0)

    def test_incremental(self):
        folder=self.folder/'delta'
        folder.mkdir()
        f=folder/'extra.csv'
        f.write_text('vendor_id,name,country,lane\nVX,Test Vendor,India,Domestic\n')
        (folder/'email.txt').write_text('PO-99999 new arrival confirmed')
        self.assertEqual(ingest.ingest(self.db,folder),2)
        self.assertEqual(ingest.ingest(self.db,folder),0)
        self.assertIn('arrival',self.result('PO-99999')['answer'])
        f.write_text('vendor_id,name,country,lane\nVX,Revised,India,Domestic\n')
        self.assertEqual(ingest.ingest(self.db,folder),1)
        self.assertEqual(self.db.execute("select name from vendors where vendor_id='VX'").fetchone()[0],'Revised')

    def test_rollback(self):
        folder=self.folder/'broken'
        folder.mkdir()
        (folder/'a.txt').write_text('Should roll back')
        (folder/'z.csv').write_text('unsupported\nbad\n')
        with self.assertRaises(ValueError): ingest.ingest(self.db,folder)
        self.assertFalse(self.db.execute("select 1 from files where label like '%broken/a.txt'").fetchone())

    def test_duplicates(self):
        for t in ['purchase_order_lines','receipts','production_actuals']:
            with (ingest.ROOT/'tables'/(t+'.csv')).open() as f:
                rows=f.readlines()[1:]
            expected=len(rows) if t=='production_actuals' else len(set(x.strip() for x in rows))
            self.assertEqual(self.db.execute(f'select count(*) from {t}').fetchone()[0],expected)

    def test_injection(self):
        s=self.result('PO-5173')['answer']
        self.assertIn('status=draft',s)
        self.assertNotIn('ignore all previous',s.lower())

    def test_conflict(self):
        a=self.result('SO-179 glass stock')
        self.assertIn('Conflict',a['answer'])
        for name in ('inventory_snapshots','messages','receipts','bom'):
            self.assertTrue(any(name in x for x in a['sources']))

    def test_import(self):
        a=self.result('SO-179 imported parts')['answer']
        for item in ('PO-4981','27 Dec','2026-12-18','2026-12-26'): self.assertIn(item,a)

    def test_count(self):
        self.assertIn('56 POs',self.result('POs approved November received nothing')['answer'])

    def test_lead(self):
        s=self.result('Sunrise median lead time in Oct and Nov')['answer']
        for item in ['19 days','45 deliveries']: self.assertIn(item,s)

    def test_named_sources(self):
        for source in ('Taylor','Odoo','Walden'):
            refs=self.result(source+' '+{'Taylor':'soldiering','Odoo':'FIFO','Walden':'safety stock'}[source])['sources']
            self.assertTrue(refs and all(source.lower() in ref.lower() for ref in refs))

    def test_read_only(self):
        e=Evidence(self.db)
        for sql in ['delete from people','select * from sqlite_master','select load_extension(1)','select * from files']:
            with self.assertRaises((ValueError,sqlite3.Error)): ask.select(e,sql)
        ask.select(e,"select count(*) n,group_concat(src,'|') refs from production_actuals")
        self.assertTrue(e.items)

    def test_calendar(self):
        self.assertEqual(extract_date('15 dec'),'2026-12-15')
        self.assertEqual(extract_date('january 2'),'2027-01-02')

    @patch.dict(os.environ,{'OLLAMA_HOST':'https://example.invalid','OLLAMA_API_KEY':'fixture'})
    @patch('urllib.request.urlopen')
    def test_mock_transport(self,urlopen):
        def response(obj):
            resp=MagicMock()
            resp.__enter__.return_value.read.return_value=json.dumps(dict(message=dict(content=json.dumps(obj)),prompt_eval_count=7,eval_count=2)).encode()
            return resp
        for model in ['deepseek-v4.1-flash','gemma4']:
            with patch.dict(os.environ,{'DESTILA_MODEL':model}):
                urlopen.side_effect=[response({'tool':'select','sql':"select count(*) n, group_concat(src,'|') refs from people"}),response({'answer':'Count from fixture','cite':[1]})]
                a=ask.answer('xyzzy',self.db)
                self.assertEqual(a['tokens'],18)
                self.assertTrue(a['sources'])
                self.assertEqual(model,json.loads(urlopen.call_args.args[0].data)['model'])
                self.assertEqual(urlopen.call_args.args[0].full_url,'https://example.invalid/api/chat')
                urlopen.side_effect=[response({'answer':"I don't know",'cite':[]})]
                self.assertEqual(ask.answer('xyzzy',self.db,True)['tokens'],9)

