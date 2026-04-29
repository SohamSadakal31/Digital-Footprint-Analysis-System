import unittest
from datetime import datetime, timezone, timedelta
from app import create_app
from database import db, User, ScheduledScan

class TestSchedules(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config['TESTING'] = True
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.client = self.app.test_client()
        db.create_all()

        self.u = User(email="sched@dfas.local", role="analyst", full_name="Sched User")
        self.u.set_password("pass")
        db.session.add(self.u)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def _headers(self):
        self.client.post("/api/auth/login", json={"email": "sched@dfas.local", "password": "pass"})
        token = self.client.get_cookie("csrf_access_token")
        return {"X-CSRF-TOKEN": token.value if token else ""}

    def test_create_schedule_validates_frequency(self):
        headers = self._headers()
        
        # Valid freq
        resp = self.client.post("/api/schedule/", json={
            "target": "example", "target_username": "example",
            "scan_mode": "quick", "frequency": "daily"
        }, headers=headers)
        self.assertEqual(resp.status_code, 201)

        # Invalid freq
        resp2 = self.client.post("/api/schedule/", json={
            "target": "example2", "target_username": "example2",
            "scan_mode": "quick", "frequency": "hourly"
        }, headers=headers)
        self.assertEqual(resp2.status_code, 400)
    
    def test_process_schedules_spawns_tasks(self):
        from tasks import process_schedules
        
        # Create a schedule that is due now
        sched = ScheduledScan(
            user_id=self.u.id, target_username="due_user", frequency="daily",
            next_run=datetime.utcnow() - timedelta(minutes=5)
        )
        db.session.add(sched)
        db.session.commit()
        
        # Call the beat evaluator
        with unittest.mock.patch('tasks.run_scan_task.delay') as mock_delay:
            process_schedules()
            mock_delay.assert_called_once()
            
        # Ensure next run was incremented
        updated_sched = ScheduledScan.query.get(sched.id)
        self.assertGreater(updated_sched.next_run, datetime.utcnow())

if __name__ == "__main__":
    unittest.main()
