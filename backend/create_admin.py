from app import create_app
from database import db, User

app = create_app()
with app.app_context():
    u = User.query.filter_by(email='admin@dfas.local').first()
    if not u:
        u = User(email='admin@dfas.local', full_name='System Admin', role='admin')
        db.session.add(u)
    else:
        u.role = 'admin'
    u.set_password('AdminPassword123!')
    db.session.commit()
    print('✅ Admin user ready: admin@dfas.local / AdminPassword123!')
