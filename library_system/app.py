# ============================================
# Library Management System - Flask Backend
# app.py
# ============================================

from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_mysqldb import MySQL
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import date
import MySQLdb.cursors

# ============================================
# App Configuration
# ============================================
app = Flask(__name__)

# Secret key for sessions - change this to something random in production
app.secret_key = 'library_secret_key_2024'

# MySQL Configuration - update these with your MySQL credentials
app.config['MYSQL_HOST'] = 'localhost'
app.config['MYSQL_USER'] = 'root'           # Your MySQL username
app.config['MYSQL_PASSWORD'] = ''           # Your MySQL password
app.config['MYSQL_DB'] = 'library_db'
app.config['MYSQL_CURSORCLASS'] = 'DictCursor'

mysql = MySQL(app)


# ============================================
# Helper Decorators (Login Protection)
# ============================================

def login_required(f):
    """Decorator: redirect to login if not logged in"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to continue.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


def admin_required(f):
    """Decorator: only allow admin users"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to continue.', 'warning')
            return redirect(url_for('login'))
        if session.get('role') != 'admin':
            flash('Access denied. Admins only.', 'danger')
            return redirect(url_for('student_dashboard'))
        return f(*args, **kwargs)
    return decorated_function


# ============================================
# SETUP ROUTE - Creates admin account once
# Visit /setup to create the default admin
# ============================================

@app.route('/setup')
def setup():
    """Creates a default admin account. Only run this once."""
    cursor = mysql.connection.cursor()
    
    # Check if admin already exists
    cursor.execute("SELECT * FROM users WHERE email = 'admin@library.com'")
    existing = cursor.fetchone()
    
    if existing:
        return "Admin already exists! Email: admin@library.com | Password: admin123"
    
    # Create admin with hashed password
    hashed_pw = generate_password_hash('admin123')
    cursor.execute(
        "INSERT INTO users (name, email, password, role) VALUES (%s, %s, %s, %s)",
        ('Administrator', 'admin@library.com', hashed_pw, 'admin')
    )
    mysql.connection.commit()
    cursor.close()
    return "Admin created! Email: admin@library.com | Password: admin123 | <a href='/login'>Go to Login</a>"


# ============================================
# AUTH ROUTES: Register, Login, Logout
# ============================================

@app.route('/')
def home():
    """Redirect home to login page"""
    return redirect(url_for('login'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    """Student registration page"""
    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip()
        password = request.form['password']
        confirm_password = request.form['confirm_password']

        # Basic validation
        if not name or not email or not password:
            flash('All fields are required.', 'danger')
            return render_template('register.html')

        if password != confirm_password:
            flash('Passwords do not match.', 'danger')
            return render_template('register.html')

        cursor = mysql.connection.cursor()

        # Check if email already exists
        cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
        existing_user = cursor.fetchone()

        if existing_user:
            flash('Email already registered. Please login.', 'warning')
            cursor.close()
            return render_template('register.html')

        # Hash password and insert user
        hashed_pw = generate_password_hash(password)
        cursor.execute(
            "INSERT INTO users (name, email, password, role) VALUES (%s, %s, %s, 'user')",
            (name, email, hashed_pw)
        )
        mysql.connection.commit()
        cursor.close()

        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    """Login page for both students and admins"""
    if request.method == 'POST':
        email = request.form['email'].strip()
        password = request.form['password']

        cursor = mysql.connection.cursor()
        cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
        user = cursor.fetchone()
        cursor.close()

        if user and check_password_hash(user['password'], password):
            # Store user info in session
            session['user_id'] = user['id']
            session['user_name'] = user['name']
            session['role'] = user['role']

            flash(f"Welcome, {user['name']}!", 'success')

            # Redirect based on role
            if user['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))
            else:
                return redirect(url_for('student_dashboard'))
        else:
            flash('Invalid email or password.', 'danger')

    return render_template('login.html')


@app.route('/logout')
def logout():
    """Clear session and logout"""
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))


# ============================================
# STUDENT ROUTES
# ============================================

@app.route('/dashboard')
@login_required
def student_dashboard():
    """Student home dashboard"""
    if session.get('role') == 'admin':
        return redirect(url_for('admin_dashboard'))

    cursor = mysql.connection.cursor()
    user_id = session['user_id']

    # Count currently borrowed books
    cursor.execute(
        "SELECT COUNT(*) as count FROM borrow_records WHERE user_id = %s AND status = 'borrowed'",
        (user_id,)
    )
    borrowed_count = cursor.fetchone()['count']

    # Count total books ever borrowed
    cursor.execute(
        "SELECT COUNT(*) as count FROM borrow_records WHERE user_id = %s",
        (user_id,)
    )
    total_borrowed = cursor.fetchone()['count']

    # Get currently borrowed books with book details
    cursor.execute("""
        SELECT br.id, b.title, b.author, b.category, br.borrow_date
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        WHERE br.user_id = %s AND br.status = 'borrowed'
        ORDER BY br.borrow_date DESC
    """, (user_id,))
    current_books = cursor.fetchall()

    # Get total available books
    cursor.execute("SELECT COUNT(*) as count FROM books WHERE available_quantity > 0")
    available_books = cursor.fetchone()['count']

    cursor.close()

    return render_template('student_dashboard.html',
                           borrowed_count=borrowed_count,
                           total_borrowed=total_borrowed,
                           current_books=current_books,
                           available_books=available_books)


@app.route('/books')
@login_required
def books():
    """View all available books with search"""
    search = request.args.get('search', '').strip()
    category = request.args.get('category', '').strip()

    cursor = mysql.connection.cursor()

    # Build query based on search/filter
    query = "SELECT * FROM books WHERE 1=1"
    params = []

    if search:
        query += " AND (title LIKE %s OR author LIKE %s)"
        params.extend([f'%{search}%', f'%{search}%'])

    if category:
        query += " AND category = %s"
        params.append(category)

    query += " ORDER BY title ASC"
    cursor.execute(query, params)
    all_books = cursor.fetchall()

    # Get all categories for filter dropdown
    cursor.execute("SELECT DISTINCT category FROM books ORDER BY category")
    categories = cursor.fetchall()

    cursor.close()

    return render_template('books.html',
                           books=all_books,
                           categories=categories,
                           search=search,
                           selected_category=category)


@app.route('/book/<int:book_id>')
@login_required
def book_detail(book_id):
    """View single book details"""
    cursor = mysql.connection.cursor()

    cursor.execute("SELECT * FROM books WHERE id = %s", (book_id,))
    book = cursor.fetchone()

    if not book:
        flash('Book not found.', 'danger')
        return redirect(url_for('books'))

    # Check if user has already borrowed this book
    cursor.execute("""
        SELECT * FROM borrow_records
        WHERE user_id = %s AND book_id = %s AND status = 'borrowed'
    """, (session['user_id'], book_id))
    already_borrowed = cursor.fetchone()

    cursor.close()

    return render_template('book_detail.html', book=book, already_borrowed=already_borrowed)


@app.route('/borrow/<int:book_id>', methods=['POST'])
@login_required
def borrow_book(book_id):
    """Borrow a book"""
    cursor = mysql.connection.cursor()
    user_id = session['user_id']

    # Check book exists and is available
    cursor.execute("SELECT * FROM books WHERE id = %s", (book_id,))
    book = cursor.fetchone()

    if not book:
        flash('Book not found.', 'danger')
        return redirect(url_for('books'))

    if book['available_quantity'] <= 0:
        flash('Sorry, this book is currently not available.', 'warning')
        return redirect(url_for('book_detail', book_id=book_id))

    # Check user hasn't already borrowed this book
    cursor.execute("""
        SELECT * FROM borrow_records
        WHERE user_id = %s AND book_id = %s AND status = 'borrowed'
    """, (user_id, book_id))
    already_borrowed = cursor.fetchone()

    if already_borrowed:
        flash('You have already borrowed this book.', 'warning')
        return redirect(url_for('book_detail', book_id=book_id))

    # Create borrow record
    today = date.today()
    cursor.execute(
        "INSERT INTO borrow_records (user_id, book_id, borrow_date, status) VALUES (%s, %s, %s, 'borrowed')",
        (user_id, book_id, today)
    )

    # Decrease available quantity
    cursor.execute(
        "UPDATE books SET available_quantity = available_quantity - 1 WHERE id = %s",
        (book_id,)
    )

    mysql.connection.commit()
    cursor.close()

    flash(f'You have successfully borrowed "{book["title"]}"!', 'success')
    return redirect(url_for('student_dashboard'))


@app.route('/return/<int:record_id>', methods=['POST'])
@login_required
def return_book(record_id):
    """Return a borrowed book"""
    cursor = mysql.connection.cursor()
    user_id = session['user_id']

    # Get the borrow record
    cursor.execute(
        "SELECT * FROM borrow_records WHERE id = %s AND user_id = %s AND status = 'borrowed'",
        (record_id, user_id)
    )
    record = cursor.fetchone()

    if not record:
        flash('Borrow record not found.', 'danger')
        return redirect(url_for('student_dashboard'))

    # Update borrow record status
    today = date.today()
    cursor.execute(
        "UPDATE borrow_records SET status = 'returned', return_date = %s WHERE id = %s",
        (today, record_id)
    )

    # Increase available quantity
    cursor.execute(
        "UPDATE books SET available_quantity = available_quantity + 1 WHERE id = %s",
        (record['book_id'],)
    )

    mysql.connection.commit()
    cursor.close()

    flash('Book returned successfully!', 'success')
    return redirect(url_for('student_dashboard'))


@app.route('/history')
@login_required
def borrow_history():
    """View full borrowing history"""
    cursor = mysql.connection.cursor()
    user_id = session['user_id']

    cursor.execute("""
        SELECT br.id, b.title, b.author, b.category,
               br.borrow_date, br.return_date, br.status
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        WHERE br.user_id = %s
        ORDER BY br.borrow_date DESC
    """, (user_id,))
    history = cursor.fetchall()

    cursor.close()
    return render_template('borrow_history.html', history=history)


# ============================================
# ADMIN ROUTES
# ============================================

@app.route('/admin/dashboard')
@admin_required
def admin_dashboard():
    """Admin main dashboard with statistics"""
    cursor = mysql.connection.cursor()

    # Stats
    cursor.execute("SELECT COUNT(*) as count FROM books")
    total_books = cursor.fetchone()['count']

    cursor.execute("SELECT COUNT(*) as count FROM users WHERE role = 'user'")
    total_users = cursor.fetchone()['count']

    cursor.execute("SELECT COUNT(*) as count FROM borrow_records WHERE status = 'borrowed'")
    active_borrows = cursor.fetchone()['count']

    cursor.execute("SELECT COUNT(*) as count FROM borrow_records")
    total_borrows = cursor.fetchone()['count']

    # Recent borrow activity
    cursor.execute("""
        SELECT br.id, u.name as user_name, b.title, br.borrow_date, br.status
        FROM borrow_records br
        JOIN users u ON br.user_id = u.id
        JOIN books b ON br.book_id = b.id
        ORDER BY br.borrow_date DESC
        LIMIT 10
    """)
    recent_activity = cursor.fetchall()

    cursor.close()

    return render_template('admin_dashboard.html',
                           total_books=total_books,
                           total_users=total_users,
                           active_borrows=active_borrows,
                           total_borrows=total_borrows,
                           recent_activity=recent_activity)


@app.route('/admin/books')
@admin_required
def admin_books():
    """Admin: view all books"""
    cursor = mysql.connection.cursor()
    cursor.execute("SELECT * FROM books ORDER BY title")
    all_books = cursor.fetchall()
    cursor.close()
    return render_template('admin_books.html', books=all_books)


@app.route('/admin/books/add', methods=['GET', 'POST'])
@admin_required
def admin_add_book():
    """Admin: add a new book"""
    if request.method == 'POST':
        title = request.form['title'].strip()
        author = request.form['author'].strip()
        category = request.form['category'].strip()
        quantity = int(request.form['quantity'])
        description = request.form.get('description', '').strip()

        if not title or not author or not category or quantity < 1:
            flash('Please fill in all required fields.', 'danger')
            return render_template('admin_add_book.html')

        cursor = mysql.connection.cursor()
        cursor.execute("""
            INSERT INTO books (title, author, category, quantity, available_quantity, description)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (title, author, category, quantity, quantity, description))
        mysql.connection.commit()
        cursor.close()

        flash(f'Book "{title}" added successfully!', 'success')
        return redirect(url_for('admin_books'))

    return render_template('admin_add_book.html')


@app.route('/admin/books/edit/<int:book_id>', methods=['GET', 'POST'])
@admin_required
def admin_edit_book(book_id):
    """Admin: edit an existing book"""
    cursor = mysql.connection.cursor()

    if request.method == 'POST':
        title = request.form['title'].strip()
        author = request.form['author'].strip()
        category = request.form['category'].strip()
        quantity = int(request.form['quantity'])
        description = request.form.get('description', '').strip()

        # Get current book to calculate available_quantity adjustment
        cursor.execute("SELECT * FROM books WHERE id = %s", (book_id,))
        book = cursor.fetchone()

        # Adjust available quantity based on new total quantity
        diff = quantity - book['quantity']
        new_available = max(0, book['available_quantity'] + diff)

        cursor.execute("""
            UPDATE books
            SET title=%s, author=%s, category=%s, quantity=%s,
                available_quantity=%s, description=%s
            WHERE id=%s
        """, (title, author, category, quantity, new_available, description, book_id))
        mysql.connection.commit()
        cursor.close()

        flash('Book updated successfully!', 'success')
        return redirect(url_for('admin_books'))

    # GET: load book data into form
    cursor.execute("SELECT * FROM books WHERE id = %s", (book_id,))
    book = cursor.fetchone()
    cursor.close()

    if not book:
        flash('Book not found.', 'danger')
        return redirect(url_for('admin_books'))

    return render_template('admin_edit_book.html', book=book)


@app.route('/admin/books/delete/<int:book_id>', methods=['POST'])
@admin_required
def admin_delete_book(book_id):
    """Admin: delete a book"""
    cursor = mysql.connection.cursor()

    # Check if book has active borrows
    cursor.execute(
        "SELECT COUNT(*) as count FROM borrow_records WHERE book_id = %s AND status = 'borrowed'",
        (book_id,)
    )
    active = cursor.fetchone()['count']

    if active > 0:
        flash('Cannot delete: this book is currently borrowed by students.', 'danger')
        return redirect(url_for('admin_books'))

    cursor.execute("DELETE FROM books WHERE id = %s", (book_id,))
    mysql.connection.commit()
    cursor.close()

    flash('Book deleted successfully.', 'success')
    return redirect(url_for('admin_books'))


@app.route('/admin/borrows')
@admin_required
def admin_borrows():
    """Admin: view all borrow records"""
    status_filter = request.args.get('status', '')

    cursor = mysql.connection.cursor()

    query = """
        SELECT br.id, u.name as user_name, u.email, b.title, b.author,
               br.borrow_date, br.return_date, br.status
        FROM borrow_records br
        JOIN users u ON br.user_id = u.id
        JOIN books b ON br.book_id = b.id
    """

    if status_filter in ('borrowed', 'returned'):
        query += " WHERE br.status = %s"
        cursor.execute(query + " ORDER BY br.borrow_date DESC", (status_filter,))
    else:
        cursor.execute(query + " ORDER BY br.borrow_date DESC")

    records = cursor.fetchall()
    cursor.close()

    return render_template('admin_borrows.html', records=records, status_filter=status_filter)


@app.route('/admin/borrows/return/<int:record_id>', methods=['POST'])
@admin_required
def admin_return_book(record_id):
    """Admin: mark a book as returned"""
    cursor = mysql.connection.cursor()

    cursor.execute(
        "SELECT * FROM borrow_records WHERE id = %s AND status = 'borrowed'",
        (record_id,)
    )
    record = cursor.fetchone()

    if not record:
        flash('Record not found or already returned.', 'danger')
        return redirect(url_for('admin_borrows'))

    today = date.today()
    cursor.execute(
        "UPDATE borrow_records SET status = 'returned', return_date = %s WHERE id = %s",
        (today, record_id)
    )
    cursor.execute(
        "UPDATE books SET available_quantity = available_quantity + 1 WHERE id = %s",
        (record['book_id'],)
    )
    mysql.connection.commit()
    cursor.close()

    flash('Book marked as returned.', 'success')
    return redirect(url_for('admin_borrows'))


@app.route('/admin/users')
@admin_required
def admin_users():
    """Admin: view all registered users"""
    cursor = mysql.connection.cursor()

    cursor.execute("""
        SELECT u.id, u.name, u.email, u.role, u.created_at,
               COUNT(br.id) as total_borrows,
               SUM(CASE WHEN br.status = 'borrowed' THEN 1 ELSE 0 END) as active_borrows
        FROM users u
        LEFT JOIN borrow_records br ON u.id = br.user_id
        WHERE u.role = 'user'
        GROUP BY u.id
        ORDER BY u.name
    """)
    users = cursor.fetchall()
    cursor.close()

    return render_template('admin_users.html', users=users)


@app.route('/admin/users/delete/<int:user_id>', methods=['POST'])
@admin_required
def admin_delete_user(user_id):
    """Admin: delete a user"""
    cursor = mysql.connection.cursor()
    cursor.execute("DELETE FROM users WHERE id = %s AND role = 'user'", (user_id,))
    mysql.connection.commit()
    cursor.close()
    flash('User deleted successfully.', 'success')
    return redirect(url_for('admin_users'))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)