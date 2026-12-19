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

    def test_message_intent_uses_supplier_claims(self):
        result=self.result('What must happen before dispatch for PO-4909?')
        self.assertIn('payment',result['answer'].lower())
        self.assertTrue(all('messages/' in src for src in result['sources']))
        self.assertIn('trace_messages',result['tool_calls'])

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

    def test_independent_aggregates(self):
        cases=[
            ("How many import suppliers are there?","select count(*) from vendors where lane='Import'"),
            ("How many domestic suppliers are there?","select count(*) from vendors where lane='Domestic'"),
            ("How many units were built in November?","select sum(built_qty) from production_actuals where build_date like '2026-11%'"),
            ("How many units passed quality in October?","select sum(qty_passed) from quality_checks where checked_at like '2026-10%'"),
            ("How many draft POs were there in November?","select count(*) from purchase_orders where approved_at='' and created_at like '2026-11%'"),
        ]
        for question,sql in cases:
            with self.subTest(question=question):
                expected=self.db.execute(sql).fetchone()[0]
                output=self.result(question)
                self.assertIn(f'[1] {expected} ',output['answer'])
                self.assertTrue(output['sources'])

    def test_target_build_date(self):
        output=self.result('Why is SO-169 induction build blocked on 24 December?')
        risk_lines=[line for line in output['answer'].splitlines() if 'exposed INR' in line]
        self.assertTrue(risk_lines)
        self.assertTrue(all(line.endswith('2026-12-24') for line in risk_lines))

    def test_order_progress(self):
        output=self.result('How many units have been built for SO-106?')
        expected=self.db.execute("select sum(built_qty) from production_actuals where so_id='SO-106'").fetchone()[0]
        self.assertIn(f'total built {expected}',output['answer'])

    @patch.dict(os.environ,{'OLLAMA_HOST':'https://example.invalid'})
    @patch('ask.chat')
    def test_invalid_model_citation_retried(self,chat):
        chat.side_effect=[
            ({'answer':'Invented','cite':[999]},5),
            ({'answer':'Rohan Mehta','cite':[1]},7),
        ]
        output=ask.answer('Who buys PO-5054?',self.db)
        self.assertEqual(output['answer'],'Rohan Mehta')
        self.assertEqual(output['tokens'],12)
        self.assertEqual(chat.call_count,2)

    @patch.dict(os.environ,{'DESTILA_PROVIDER':'openrouter','OPENROUTER_API_KEY':'fixture','DESTILA_MODEL':'openrouter/free'})
    @patch('urllib.request.urlopen')
    def test_openrouter_transport(self,urlopen):
        response=MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({
            'choices':[{'message':{'content':'{"answer":"Rohan Mehta","cite":[1]}'}}],
            'usage':{'total_tokens':42},
        }).encode()
        urlopen.return_value=response
        result=ask.answer('Who buys PO-5054?',self.db)
        request=urlopen.call_args.args[0]
        self.assertEqual(request.full_url,'https://openrouter.ai/api/v1/chat/completions')
        self.assertEqual(json.loads(request.data)['model'],'openrouter/free')
        self.assertEqual(result['tokens'],42)
        self.assertTrue(result['sources'])
        with self.assertRaisesRegex(ValueError,'free model ID'):
            ask.openrouter_chat([], 'paid/model')

    @patch.dict(os.environ,{'DESTILA_PROVIDER':'groq','GROQ_API_KEY':'fixture','DESTILA_MODEL':'openai/gpt-oss-20b'})
    @patch('urllib.request.urlopen')
    def test_groq_transport(self,urlopen):
        response=MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({
            'choices':[{'message':{'content':'{"answer":"Rohan Mehta","cite":[1]}'}}],
            'usage':{'total_tokens':37},
        }).encode()
        urlopen.return_value=response
        result=ask.answer('Who buys PO-5054?',self.db)
        request=urlopen.call_args.args[0]
        self.assertEqual(request.full_url,'https://api.groq.com/openai/v1/chat/completions')
        self.assertEqual(json.loads(request.data)['model'],'openai/gpt-oss-20b')
        self.assertEqual(result['tokens'],37)
        self.assertTrue(result['sources'])

    @patch.dict(os.environ,{'DESTILA_PROVIDER':'openrouter','OPENROUTER_API_KEY':'fixture','DESTILA_MODEL':'openrouter/free'})
    @patch('ask.chat')
    def test_empty_completion_retry(self,chat):
        chat.side_effect=[
            ({'invalid_response':'Empty completion (length)'},1024),
            ({'answer':'Rohan Mehta','cite':[1]},123),
        ]
        result=ask.answer('Who buys PO-5054?',self.db)
        self.assertEqual(result['answer'],'Rohan Mehta')
        self.assertEqual(result['tokens'],1147)
        self.assertEqual(chat.call_count,2)

    @patch.dict(os.environ,{'OLLAMA_HOST':'https://example.invalid','DESTILA_PROVIDER':'ollama'})
    @patch('ask.chat')
    def test_inline_reference_recovery(self,chat):
        chat.return_value=({'answer':'Rohan Mehta [1]'},20)
        result=ask.answer('Who buys PO-5054?',self.db)
        self.assertTrue(result['sources'])
        self.assertEqual(result['answer'],'Rohan Mehta [1]')

    def test_provenance_and_pack(self):
        e=Evidence(self.db)
        e.add('x'*16000,'tables/people.csv:2')
        e.add('visible','tables/people.csv:3')
        body,visible=e.pack_numbered()
        self.assertEqual(visible,{2})
        self.assertEqual(body,'[2] visible')
        with self.assertRaises(ValueError):
            ask.select(e,"select 1 as n, 'invented:123' as refs")
        self.assertEqual(len(e.items),2)

    def test_conflicting_delta(self):
        folder=self.folder/'dispute'
        folder.mkdir()
        original=self.db.execute("select * from vendors where vendor_id='V01'").fetchone()
        before=self.db.execute('select count(*) from vendors').fetchone()[0]
        (folder/'vendors.csv').write_text('vendor_id,name,country,lane\nV01,Disputed name,India,Domestic\n')
        try:
            self.assertEqual(ingest.ingest(self.db,folder),1)
            self.assertEqual(self.db.execute('select count(*) from vendors').fetchone()[0],before)
            self.assertEqual(self.db.execute("select name from vendors where vendor_id='V01'").fetchone()[0],original['name'])
            self.assertEqual(self.db.execute("select count(*) from record_conflicts where identity='V01'").fetchone()[0],1)
            self.assertIn('conflicting ERP observations',self.result('How many import suppliers?')['answer'])
        finally:
            (folder/'vendors.csv').write_text('vendor_id,name,country,lane\n')
            ingest.ingest(self.db,folder)

    def test_invalid_csv(self):
        folder=self.folder/'bad_quantity'
        folder.mkdir()
        (folder/'purchase_order_lines.csv').write_text('po_line_id,po_id,rm_code,qty,unit_price,promised_date,qty_received\nX,Y,Z,NaN,12,,0\n')
        with self.assertRaisesRegex(ValueError,'invalid numeric'):
            ingest.ingest(self.db,folder)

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

