from flask import Flask, render_template, redirect, url_for, flash, request, send_from_directory, abort
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from extensions import db, login_manager
from models import User, Post, Message
from forms import RegistrationForm, LoginForm, PostForm, MessageForm
import os
import uuid

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-change-in-production'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///flaskbird.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# ตั้งค่าโฟลเดอร์อัปโหลด
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# ลงทะเบียน extensions
db.init_app(app)
login_manager.init_app(app)
login_manager.login_view = 'login'

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

# Routes

@app.route('/')
def index():
    page = request.args.get('page', 1, type=int)
    per_page = 20

    # ดึงโพสต์: ถ้าไม่ได้ล็อกอิน → เห็นเฉพาะ approved
    # ถ้าล็อกอิน → เห็น approved + โพสต์ของตัวเอง (แม้ยังไม่อนุมัติ)
    if current_user.is_authenticated:
        posts_query = Post.query.filter(
            (Post.approved == True) | (Post.author == current_user)
        )
    else:
        posts_query = Post.query.filter_by(approved=True)

    posts_pagination = posts_query.order_by(Post.timestamp.desc()).paginate(page=page, per_page=per_page)

    form = PostForm() if current_user.is_authenticated else None

    return render_template('index.html', posts_pagination=posts_pagination, form=form)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = RegistrationForm()
    if form.validate_on_submit():
        hashed_pw = generate_password_hash(form.password.data)
        user = User(username=form.username.data, email=form.email.data, password=hashed_pw, level=1)  # ผู้ใช้ใหม่ระดับ 1
        db.session.add(user)
        db.session.commit()
        flash('Account created! You can now log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html', form=form)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data).first()
        if user and check_password_hash(user.password, form.password.data):
            login_user(user)
            return redirect(url_for('index'))
        else:
            flash('Login failed. Check email and password.', 'danger')
    return render_template('login.html', form=form)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# ✅ Route: ดูโพสต์เดี่ยว
@app.route('/post/<int:post_id>')
def view_post(post_id):
    post = Post.query.get_or_404(post_id)
    # ถ้าโพสต์ยังไม่อนุมัติ → คนทั่วไปไม่เห็น
    if not post.approved:
        # แอดมินเห็นได้
        if not current_user.is_authenticated or current_user.level != 9:
            abort(403)
    return render_template('view_post.html', post=post)


@app.route('/post', methods=['POST'])
@login_required
def post():
    form = PostForm()
    if form.validate_on_submit():
        filename = None
        if form.image.data and allowed_file(form.image.data.filename):
            file = form.image.data
            original_filename = secure_filename(file.filename)
            filename = str(uuid.uuid4()) + "_" + original_filename
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))

        # ตั้งค่า approved=False สำหรับทุกโพสต์ใหม่
        post = Post(content=form.content.data, image_filename=filename, author=current_user, approved=False)
        db.session.add(post)
        db.session.commit()
        flash('Posted! Waiting for admin approval.', 'info')
    return redirect(url_for('index'))

@app.route('/like/<int:post_id>')
@login_required
def like(post_id):
    post = Post.query.get_or_404(post_id)
    post.likes += 1
    db.session.commit()
    return redirect(url_for('index'))

# ✅ Route: ลบโพสต์
@app.route('/delete_post/<int:post_id>', methods=['POST'])
@login_required
def delete_post(post_id):
    post = Post.query.get_or_404(post_id)
    # ตรวจสอบ: ต้องเป็นเจ้าของโพสต์ หรือเป็นแอดมิน
    if post.author != current_user and current_user.level != 9:
        abort(403)  # Forbidden
    db.session.delete(post)
    db.session.commit()
    flash('Post deleted!', 'success')
    return redirect(url_for('index'))

# ✅ Route: อนุมัติโพสต์ (เฉพาะแอดมิน)
@app.route('/approve_post/<int:post_id>')
@login_required
def approve_post(post_id):
    if current_user.level != 9:
        abort(403)
    post = Post.query.get_or_404(post_id)
    post.approved = True
    db.session.commit()
    flash('Post approved!', 'success')
    return redirect(url_for('index'))

# ✅ Routes สำหรับ Direct Message

@app.route('/send_message', methods=['GET', 'POST'])
@login_required
def send_message():
    form = MessageForm()
    if form.validate_on_submit():
        recipient = User.query.filter_by(username=form.recipient.data).first()
        if recipient is None:
            flash('User not found.', 'danger')
            return redirect(url_for('send_message'))
        if recipient.id == current_user.id:
            flash('You cannot send message to yourself.', 'warning')
            return redirect(url_for('send_message'))
        msg = Message(content=form.content.data, sender=current_user, recipient=recipient)
        db.session.add(msg)
        db.session.commit()
        flash('Message sent!', 'success')
        return redirect(url_for('inbox'))
    return render_template('send_message.html', form=form)

@app.route('/inbox')
@login_required
def inbox():
    messages = Message.query.filter_by(recipient_id=current_user.id).order_by(Message.timestamp.desc()).all()
    for msg in messages:
        if not msg.is_read:
            msg.is_read = True
    db.session.commit()
    return render_template('inbox.html', messages=messages)

@app.route('/outbox')
@login_required
def outbox():
    messages = Message.query.filter_by(sender_id=current_user.id).order_by(Message.timestamp.desc()).all()
    return render_template('outbox.html', messages=messages)

# ✅ Route สำหรับให้เบราว์เซอร์แสดงรูปภาพในโฟลเดอร์ uploads
@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

# ✅ Route: แสดงทุกกระทู้ (เฉพาะแอดมินเท่านั้นที่เห็นทั้งหมด)
@app.route('/all_threads')
@login_required
def all_threads():
    if current_user.level == 9:
        # แอดมินเห็นทุกโพสต์ — รวมที่ยังไม่อนุมัติ
        posts = Post.query.order_by(Post.timestamp.desc()).all()
    else:
        # ผู้ใช้ทั่วไปเห็นเฉพาะโพสต์ที่อนุมัติแล้ว
        posts = Post.query.filter_by(approved=True).order_by(Post.timestamp.desc()).all()
    
    return render_template('all_threads.html', posts=posts)

# ✅ สร้างตารางเมื่อรัน app.py เป็นครั้งแรก
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        print("✅ สร้างตารางในฐานข้อมูลเรียบร้อยแล้ว!")
    app.run(host='0.0.0.0', port=4100, debug=True)