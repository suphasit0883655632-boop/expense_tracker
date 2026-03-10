import sqlite3
import os
from flask import Flask, render_template, request, redirect, url_for

app = Flask(__name__)

# กำหนดตำแหน่งไฟล์ฐานข้อมูลให้เป็นแบบ Absolute Path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, 'database.db')

# ฟังก์ชันสำหรับเชื่อมต่อฐานข้อมูล
def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

# สร้างตารางในฐานข้อมูลถ้ายังไม่มี
def init_db():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            amount REAL NOT NULL,
            type TEXT NOT NULL,
            category TEXT,
            date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

@app.route('/')
def index():
    conn = get_db_connection()
    transactions = conn.execute('SELECT * FROM transactions ORDER BY date DESC').fetchall()
    
    # คำนวณสรุปยอด
    total_income = conn.execute("SELECT SUM(amount) FROM transactions WHERE type='income'").fetchone()[0] or 0
    total_expense = conn.execute("SELECT SUM(amount) FROM transactions WHERE type='expense'").fetchone()[0] or 0
    balance = total_income - total_expense
    
    conn.close()
    return render_template('index.html', transactions=transactions, 
                           income=total_income, expense=total_expense, balance=balance)

@app.route('/admin')
def admin():
    conn = get_db_connection()
    transactions = conn.execute('SELECT * FROM transactions ORDER BY date DESC').fetchall()
    conn.close()
    return render_template('admin.html', transactions=transactions)

@app.route('/export')
def export_csv():
    import csv
    from io import StringIO
    from flask import make_response
    
    conn = get_db_connection()
    transactions = conn.execute('SELECT * FROM transactions ORDER BY date DESC').fetchall()
    conn.close()
    
    si = StringIO()
    cw = csv.writer(si)
    cw.writerow(['ID', 'รายการ', 'จำนวนเงิน', 'ประเภท', 'หมวดหมู่', 'วันที่'])
    for row in transactions:
        cw.writerow([row['id'], row['title'], row['amount'], row['type'], row['category'], row['date']])
    
    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = "attachment; filename=transactions_export.csv"
    output.headers["Content-type"] = "text/csv; charset=utf-8-sig"
    return output

@app.route('/add', methods=['POST'])
def add_transaction():
    title = request.form['title']
    amount = float(request.form['amount'])
    type = request.form['type']
    category = request.form['category']

    if title and amount:
        conn = get_db_connection()
        conn.execute('INSERT INTO transactions (title, amount, type, category) VALUES (?, ?, ?, ?)',
                     (title, amount, type, category))
        conn.commit()
        conn.close()
    
    return redirect(url_for('index'))

@app.route('/delete/<int:id>')
def delete_transaction(id):
    conn = get_db_connection()
    conn.execute('DELETE FROM transactions WHERE id = ?', (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('index'))

if __name__ == '__main__':
    init_db()
    app.run(debug=True)
