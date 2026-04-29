"""Background worker tasks."""

from app import create_app
from celery_app import celery_app
from core.pipeline import run_scan_pipeline


flask_app = create_app()


@celery_app.task(name="dfas.scan.run", bind=True)
def run_scan_task(self, scan_id: int):
    """Run a scan inside a Celery worker."""
    with flask_app.app_context():
        run_scan_pipeline(
            scan_id,
            execution_backend="celery",
            task_id=self.request.id,
        )


@celery_app.task(name="dfas.schedules.process")
def process_schedules():
    """Evaluate and trigger due scheduled scans."""
    from database import db, ScheduledScan, Scan
    from datetime import datetime, timezone

    with flask_app.app_context():
        now = datetime.utcnow()
        due_schedules = ScheduledScan.query.filter(
            ScheduledScan.active == True,
            (ScheduledScan.next_run <= now) | (ScheduledScan.next_run == None)
        ).all()

        for sched in due_schedules:
            new_scan = Scan(
                user_id=sched.user_id,
                target_name=sched.target_username,
                target_username=sched.target_username,
                mode="quick",
                execution_backend="celery",
                status="queued"
            )
            db.session.add(new_scan)
            db.session.flush()
            
            # Start task
            run_scan_task.delay(new_scan.id)

            # Update next_run
            from api.schedule import _compute_next_run
            sched.last_run = now
            sched.next_run = _compute_next_run(sched.frequency)
            db.session.add(sched)
            
        db.session.commit()


# Celery Beat Config
celery_app.conf.beat_schedule = {
    'process-scheduled-scans': {
        'task': 'dfas.schedules.process',
        'schedule': 300.0,  # Run every 5 minutes
    },
}
