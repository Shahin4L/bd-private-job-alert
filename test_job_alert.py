import unittest
from unittest.mock import patch, Mock
from datetime import date
import job_alert as j
TODAY=date(2026,12,7)
class Tests(unittest.TestCase):
    def job(self,**kw):
        d=dict(title='Assistant Manager - Logistics',company='Example',location='Dhaka',url='https://example.com/job/1',source='Test',published='2026-12-07')
        d.update(kw);return j.Job(**d)
    def test_salary_rules(self):
        for text,status in [('BDT 50000','confirmed'),('Tk 40000','exclude'),('৳35,000–50,000','review'),('BDT 25000–35000','exclude'),('','unknown'),('Negotiable','unknown'),('company policy','unknown'),('USD 1000','review'),('BDT 600000 yearly','review'),('৳৫০,০০০','confirmed'),('BDT up to 40000','exclude'),('BDT 40k–60k','review'),('BDT from 45000','confirmed'),('BDT 45000 period unspecified','review')]:
            with self.subTest(text=text): self.assertEqual(j.salary_status(text),status)
    def test_matching(self):
        self.assertIsNotNone(j.match(self.job(),TODAY))
    def test_salary_rejected(self):
        self.assertIsNone(j.match(self.job(salary='BDT 30000'),TODAY))
    def test_unknown_salary_kept(self):
        self.assertEqual(j.match(self.job(),TODAY)['salary_status'],'unknown')
    def test_outside_bangladesh(self):
        self.assertIsNone(j.match(self.job(location='London'),TODAY))
    def test_junior(self):
        self.assertIsNone(j.match(self.job(title='Logistics Officer'),TODAY))
    def test_unrelated(self):
        self.assertIsNone(j.match(self.job(title='Marketing Manager'),TODAY))
    def test_government(self):
        self.assertIsNone(j.match(self.job(company='Ministry of Education'),TODAY))
    def test_expired(self):
        self.assertIsNone(j.match(self.job(deadline='2026-12-06'),TODAY))
    def test_due_today(self):
        self.assertIsNotNone(j.match(self.job(deadline='2026-12-07'),TODAY))
    def test_deadline_text(self):
        self.assertEqual(j.deadline_from_text('Apply by: 15 Dec 2026'),'2026-12-15')
    def test_canonical(self):
        self.assertEqual(j.job_key(self.job(url='https://example.com/job/1?utm_source=x')),j.job_key(self.job()))
    def test_duplicate_company(self):
        self.assertEqual(j.duplicate_key(self.job()),j.duplicate_key(self.job(url='https://example.org/different')))
    def test_lever(self):
        rows=j.lever_rows([{'text':'Manager, Logistics','categories':{'location':'Dhaka'},'hostedUrl':'https://jobs.lever.co/x/1','publishedAt':'2026-12-07','salaryRange':{'currency':'BDT','min':50000,'max':80000,'interval':'monthly'}}],{'company':'X'})
        self.assertEqual(j.match(rows[0],TODAY)['salary_status'],'confirmed')
    def test_ashby(self):
        rows=j.ashby_rows([{'title':'Manager, Procurement','location':'Dhaka','jobUrl':'https://jobs.ashbyhq.com/x/1','isListed':True,'publishedAt':'2026-12-07'}],{'company':'X'})
        self.assertIsNotNone(j.match(rows[0],TODAY))
    def test_greenhouse(self):
        rows=j.greenhouse_rows([{'title':'Senior Manager - Sourcing','location':{'name':'Bangladesh'},'absolute_url':'https://job-boards.greenhouse.io/x/jobs/1','first_published':'2026-12-07'}],{'company':'X'})
        self.assertIsNotNone(j.match(rows[0],TODAY))
    @patch('job_alert.get_json')
    def test_smart(self,get):
        get.side_effect=[{'content':[{'id':'1','releasedDate':'2026-12-07','name':'Manager - Supply Chain','location':{'city':'Dhaka','country':'bd'}}]},{'jobAd':{'sections':{'jobDescription':{'text':'Salary: BDT 65000'}}}}]
        self.assertEqual(j.match(j.smart_rows({'id':'X','company':'X'})[0],TODAY)['salary_status'],'confirmed')
    def test_mail(self):
        rows=j.parse_alert_html('<li><a href="https://www.linkedin.com/jobs/view/logistics-manager-123/?trackingId=secret">Logistics Manager</a> Dhaka, Bangladesh Posted: 2026-12-07</li>')
        self.assertEqual(len(rows),1);self.assertEqual(rows[0].url,'https://www.linkedin.com/jobs/view/123/')
    def test_tracking_rejected(self):
        self.assertEqual(j.mail_job_url('https://example.net/redirect?token=secret'),'')
    @patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'fake','TELEGRAM_CHAT_ID':'fake'})
    @patch('job_alert.requests.post')
    def test_telegram_success(self,post):
        post.return_value=Mock(ok=True,status_code=200);post.return_value.json.return_value={'ok':True}
        self.assertIsNone(j.send('test'))
    @patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'fake','TELEGRAM_CHAT_ID':'fake'})
    @patch('job_alert.requests.post')
    def test_telegram_failure(self,post):
        post.return_value=Mock(ok=False,status_code=403)
        with self.assertRaisesRegex(RuntimeError,'403'): j.send('test')
    @patch('job_alert.fetch_mail',return_value=None)
    @patch('job_alert.fetch_board',side_effect=ValueError('test'))
    @patch('job_alert.send')
    def test_all_sources_failed(self,send,*_):
        self.assertEqual(j.run(dry=True),1);send.assert_not_called()
    def test_freshness_only(self):
        for value in ('', '2026-12-06', '2026-12-08'):
            self.assertIsNone(j.match(self.job(published=value),TODAY))
        self.assertIsNotNone(j.match(self.job(published='2026-12-06T18:30:00Z'),TODAY))

    def test_undated_email_ignored(self):
        self.assertEqual(j.parse_alert_html('<li><a href="https://www.linkedin.com/jobs/view/123/">Logistics Manager</a> Dhaka, Bangladesh</li>'), [])

    @patch('job_alert.fetch_mail',return_value=None)
    @patch('job_alert.fetch_board')
    @patch('job_alert.load_state')
    @patch('job_alert.send')
    def test_repeat_never_sent_even_weekly_or_urgent(self,send,load,board,mail):
        now=j.datetime.now(j.TZ).date().isoformat()
        job=self.job(published=now,deadline=now)
        board.return_value=[job]
        load.return_value={j.job_key(job):{'seen':now}}
        with patch('job_alert.STATE') as state, patch('job_alert.LEGACY_STATE') as legacy:
            state.exists.return_value=True
            self.assertEqual(j.run(weekly=True),0)
        send.assert_called_once(); self.assertIn("New eligible jobs: 0", send.call_args.args[0])

    @patch('job_alert.fetch_mail',return_value=None)
    @patch('job_alert.fetch_board',return_value=[])
    @patch('job_alert.load_state',return_value={})
    @patch('job_alert.send')
    def test_empty_no_message(self,send,*_):
        with patch('job_alert.STATE') as state:
            state.exists.return_value=True
            self.assertEqual(j.run(),0)
        send.assert_called_once(); self.assertIn("New eligible jobs: 0", send.call_args.args[0])

    def test_report_format(self):
        m=j.match(self.job(),TODAY)
        text=j.format_job(m,2)
        self.assertIn('02. Example',text)
        self.assertEqual(text.count('https://example.com/job/1'),1)

    def test_legacy_history_migration_and_validation(self):
        import tempfile
        from pathlib import Path
        import json
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)/'data'/'sent.json'
            legacy=Path(tmp)/'legacy.json'
            old={'hash':{'seen':'2026-12-06','urgent':True}}
            legacy.write_text(json.dumps(old))
            with patch('job_alert.STATE',state),patch('job_alert.LEGACY_STATE',legacy):
                self.assertEqual(j.load_state(),old)
                j.save_state(old)
                legacy.unlink()
                self.assertEqual(j.load_state(),old)
                state.write_text('{"bad":{}}')
                with self.assertRaises(RuntimeError): j.load_state()
    @patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'fake','TELEGRAM_CHAT_ID':'fake'})
    @patch('job_alert.requests.post',side_effect=j.requests.Timeout())
    def test_uncertain_delivery_not_retried(self,post):
        with self.assertRaises(j.DeliveryUncertain): j.send('test')
        self.assertEqual(post.call_count,1)

    @patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'fake','TELEGRAM_CHAT_ID':'fake'})
    @patch('job_alert.requests.post')
    def test_oversize_message_never_sent(self,post):
        with self.assertRaises(RuntimeError): j.send('x'*4097)
        post.assert_not_called()

    @patch('job_alert.fetch_mail',return_value=None)
    @patch('job_alert.fetch_board')
    @patch('job_alert.load_state',return_value={})
    @patch('job_alert.send',side_effect=j.DeliveryUncertain('uncertain'))
    @patch('job_alert.save_state')
    def test_uncertain_page_quarantined(self,save,send,load,board,mail):
        now=j.datetime.now(j.TZ).date().isoformat()
        job=self.job(published=now)
        board.return_value=[job]
        with patch('job_alert.STATE') as state:
            state.exists.return_value=True
            with self.assertRaises(j.DeliveryUncertain): j.run()
        self.assertTrue(save.call_args.args[0][j.job_key(job)]['uncertain'])



class RecoveryWindowTests(unittest.TestCase):
    @patch.dict("os.environ", {"JOB_RECOVERY_DAYS": "2"})
    def test_bounded_publication_recovery(self):
        from datetime import date, timedelta
        today = date(2026, 12, 10)
        self.assertTrue(j.publication_in_window(today, today))
        self.assertTrue(j.publication_in_window(today - timedelta(days=2), today))
        self.assertFalse(j.publication_in_window(today - timedelta(days=3), today))
        self.assertFalse(j.publication_in_window(today + timedelta(days=1), today))
        self.assertFalse(j.publication_in_window(None, today))

if __name__=='__main__': unittest.main()
