import os
import time
import json
import math
import io
import csv
import base64
from datetime import datetime
from flask import Flask, render_template, request, jsonify, redirect, url_for, session, Response, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
import qrcode
from cryptography.fernet import Fernet

app = Flask(__name__)
app.secret_key = 'super_secret_key_change_in_production'

# --- CONFIGURATION ---
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(BASE_DIR, 'attendance.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Encryption Key (In production, load from env)
# We generate a key if one doesn't exist, but for this demo, we use a fixed one for consistency across restarts
# In a real app, store this in a .env file
KEY_FILE = 'secret.key'
if not os.path.exists(KEY_FILE):
    key = Fernet.generate_key()
    with open(KEY_FILE, 'wb') as key_file:
        key_file.write(key)
else:
    with open(KEY_FILE, 'rb') as key_file:
        key = key_file.read()

cipher_suite = Fernet(key)
db = SQLAlchemy(app)

# --- DATABASE MODELS ---

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(20), nullable=False) # 'admin' or 'teacher'
    courses = db.relationship('Course', backref='teacher', lazy=True)

class Course(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    code = db.Column(db.String(20), unique=True, nullable=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    # Location for Geofencing
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    radius = db.Column(db.Integer, default=50) # Allowed radius in meters

class Attendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.String(50), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.now)
    status = db.Column(db.String(20), default='Present')
    ip_address = db.Column(db.String(50), nullable=True)
    
    course = db.relationship('Course', backref='attendance_records')

# --- HELPER FUNCTIONS ---

def haversine_distance(lat1, lon1, lat2, lon2):
    R = 6371000  # Earth radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    c = 2*math.atan2(math.sqrt(a), math.sqrt(1-a))
    return R * c

# --- ROUTES ---

@app.route('/')
def index():
    if 'user_id' in session:
        if session['role'] == 'admin':
            return redirect(url_for('admin_dashboard'))
        else:
            return redirect(url_for('teacher_dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        
        if user and check_password_hash(user.password_hash, password):
            session['user_id'] = user.id
            session['role'] = user.role
            session['username'] = user.username
            if user.role == 'admin':
                return redirect(url_for('admin_dashboard'))
            return redirect(url_for('teacher_dashboard'))
        
        flash('Invalid Credentials', 'error')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# --- ADMIN ROUTES ---

@app.route('/admin')
def admin_dashboard():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    
    teachers = User.query.filter_by(role='teacher').all()
    courses = Course.query.all()
    total_attendance = Attendance.query.count()
    
    return render_template('admin.html', teachers=teachers, courses=courses, total_attendance=total_attendance)

@app.route('/admin/create_user', methods=['POST'])
def create_user():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    
    username = request.form['username']
    password = request.form['password']
    role = request.form['role']
    
    if User.query.filter_by(username=username).first():
        flash('Username already exists', 'error')
    else:
        hashed_pw = generate_password_hash(password)
        new_user = User(username=username, password_hash=hashed_pw, role=role)
        db.session.add(new_user)
        db.session.commit()
        flash('User created successfully', 'success')
        
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/create_course', methods=['POST'])
def create_course():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    
    name = request.form['name']
    code = request.form['code']
    teacher_id = request.form['teacher_id']
    lat = float(request.form['latitude'])
    lon = float(request.form['longitude'])
    
    new_course = Course(name=name, code=code, teacher_id=teacher_id, latitude=lat, longitude=lon)
    db.session.add(new_course)
    db.session.commit()
    flash('Course created successfully', 'success')
    
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/export_csv')
def export_csv():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    
    teacher_id = request.args.get('teacher_id')
    course_id = request.args.get('course_id')
    
    query = Attendance.query.join(Course).join(User)
    
    if teacher_id:
        query = query.filter(Course.teacher_id == teacher_id)
    if course_id:
        query = query.filter(Attendance.course_id == course_id)
        
    records = query.all()
    
    output = io.StringIO()
    writer = csv.writer(output)
    # ... inside export_csv function ...
    writer.writerow(['Student ID', 'Course Name', 'Course Code', 'Teacher', 'Date', 'Time', 'IP Address'])
    
    for r in records:
        writer.writerow([
            r.student_id, 
            r.course.name, 
            r.course.code, 
            r.course.teacher.username,
            r.timestamp.strftime('%Y-%m-%d'),
            r.timestamp.strftime('%H:%M:%S'),
            r.ip_address # Add IP to the report
        ])
    
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-disposition": "attachment; filename=attendance_report.csv"}
    )

# --- TEACHER ROUTES ---

@app.route('/teacher')
def teacher_dashboard():
    if session.get('role') != 'teacher': return redirect(url_for('login'))
    user = User.query.get(session['user_id'])
    return render_template('teacher.html', courses=user.courses)

@app.route('/classroom/<int:course_id>')
def classroom(course_id):
    if session.get('role') != 'teacher': return redirect(url_for('login'))
    course = Course.query.get_or_404(course_id)
    return render_template('classroom.html', course=course)

@app.route('/api/get_qr/<int:course_id>')
def get_qr(course_id):
    """Generates a dynamic, encrypted QR code."""
    if session.get('role') != 'teacher': return jsonify({'error': 'Unauthorized'}), 401
    
    # Payload contains Course ID and Current Timestamp
    payload = json.dumps({
        "cid": course_id,
        "ts": time.time()
    })
    
    encrypted_data = cipher_suite.encrypt(payload.encode())
    
    # Generate QR
    qr = qrcode.QRCode(box_size=10, border=4)
    qr.add_data(encrypted_data.decode())
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    
    # Convert to Base64
    data = io.BytesIO()
    img.save(data, "PNG")
    b64_img = base64.b64encode(data.getvalue()).decode('utf-8')
    
    return jsonify({"qr_image": f"data:image/png;base64,{b64_img}"})

# --- STUDENT ROUTES ---

@app.route('/student')
def student_view():
    return render_template('student.html')

@app.route('/api/mark_attendance', methods=['POST'])
def mark_attendance():
    data = request.json
    token = data.get('token')
    lat = data.get('lat')
    lon = data.get('lon')
    student_id = data.get('student_id')
    
    # 1. CAPTURE IP (But don't block based on it)
    if request.headers.getlist("X-Forwarded-For"):
        user_ip = request.headers.getlist("X-Forwarded-For")[0]
    else:
        user_ip = request.remote_addr

    if not all([token, lat, lon, student_id]):
        return jsonify({"status": "error", "message": "Missing Data"}), 400
        
    try:
        # Decrypt Token
        decrypted = cipher_suite.decrypt(token.encode(), ttl=30)
        info = json.loads(decrypted.decode())
        course_id = info['cid']
        
        course = Course.query.get(course_id)
        if not course:
            return jsonify({"status": "error", "message": "Course Invalid"}), 404

        # CHECK: Prevent Duplicate Student ID (One student can't sign in twice)
        # We KEEP this, because a specific student ID should only appear once per class.
        today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        existing_record = Attendance.query.filter(
            Attendance.student_id == student_id,
            Attendance.course_id == course_id,
            Attendance.timestamp >= today_start
        ).first()

        if existing_record:
             return jsonify({"status": "error", "message": "You have already marked attendance today."}), 400

        # --- GEOFENCING CHECK ---
        dist = haversine_distance(lat, lon, course.latitude, course.longitude)
        if dist > course.radius:
             return jsonify({
                 "status": "error", 
                 "message": f"Geofence Failed. You are {int(dist)}m away. Max allowed: {course.radius}m"
             }), 403
             
        # --- SUCCESS: SAVE RECORD WITH IP ---
        # We record the IP here so you can catch them later in Excel
        new_record = Attendance(student_id=student_id, course_id=course_id, ip_address=user_ip)
        db.session.add(new_record)
        db.session.commit()
        
        return jsonify({"status": "success", "message": f"Marked present for {course.name}"})
        
    except Exception as e:
        return jsonify({"status": "error", "message": "QR Expired or Invalid"}), 403
# --- INIT ---
def create_initial_data():
    with app.app_context():
        db.create_all()
        # Create default Admin if not exists
        if not User.query.filter_by(username='admin').first():
            hashed = generate_password_hash('admin123')
            admin = User(username='admin', password_hash=hashed, role='admin')
            db.session.add(admin)
            db.session.commit()
            print("Admin created: user='admin', pass='admin123'")

if __name__ == '__main__':
    create_initial_data()
    app.run(debug=True, host='0.0.0.0', port=5000)