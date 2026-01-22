from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, send_file
from flask_login import login_required, current_user
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename
from utils.decorators import admin_required
from utils.excel_handler import import_students_from_excel, export_students_to_excel, export_transactions_to_excel
from models.database import db
from models.user import User
from models.consultancy import Consultancy
from models.student import Student
from models.transaction import Transaction, Announcement
from sqlalchemy import func
import os
from io import BytesIO
import pandas as pd

admin_bp = Blueprint('admin', __name__)

@admin_bp.route('/dashboard')
@login_required
@admin_required
def dashboard():
    # Get statistics
    total_consultancies = Consultancy.query.filter_by(is_active=True).count()
    total_students = Student.query.count()
    
    # Calculate fees
    total_fees = db.session.query(func.sum(Student.total_fees)).scalar() or 0
    fees_paid = db.session.query(func.sum(Student.fees_paid)).scalar() or 0
    fees_pending = total_fees - fees_paid
    
    # Get active announcements
    announcements = Announcement.query.filter_by(is_active=True).order_by(Announcement.created_at.desc()).all()
    
    stats = {
        'total_fees': total_fees,
        'fees_paid': fees_paid,
        'fees_pending': fees_pending,
        'total_consultancies': total_consultancies,
        'total_students': total_students
    }
    
    return render_template('admin/dashboard.html', stats=stats, announcements=announcements)

@admin_bp.route('/consultancies')
@login_required
@admin_required
def manage_consultancies():
    consultancies = Consultancy.query.all()
    return render_template('admin/manage_consultancies.html', consultancies=consultancies)

@admin_bp.route('/consultancies/add', methods=['POST'])
@login_required
@admin_required
def add_consultancy():
    name = request.form.get('name')
    contact_person = request.form.get('contact_person')
    email = request.form.get('email')
    phone = request.form.get('phone')
    address = request.form.get('address')
    payment_gateway_id = request.form.get('payment_gateway_id')
    payment_gateway_key = request.form.get('payment_gateway_key')
    
    # Create agent username and password
    agent_username = request.form.get('agent_username')
    agent_password = request.form.get('agent_password')
    
    try:
        # Create consultancy
        consultancy = Consultancy(
            name=name,
            contact_person=contact_person,
            email=email,
            phone=phone,
            address=address,
            payment_gateway_id=payment_gateway_id,
            payment_gateway_key=payment_gateway_key
        )
        db.session.add(consultancy)
        db.session.flush()
        
        # Create agent user
        agent = User(
            username=agent_username,
            password=generate_password_hash(agent_password),
            email=email,
            role='agent',
            consultancy_id=consultancy.id
        )
        db.session.add(agent)
        db.session.commit()
        
        flash('Consultancy and agent added successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error adding consultancy: {str(e)}', 'error')
    
    return redirect(url_for('admin.manage_consultancies'))

@admin_bp.route('/consultancies/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def delete_consultancy(id):
    consultancy = Consultancy.query.get_or_404(id)
    
    try:
        # Check if hostel has students
        student_count = Student.query.filter_by(consultancy_id=id).count()
        if student_count > 0:
            flash(f'Cannot delete hostel. It has {student_count} students assigned. Please reassign or delete students first.', 'error')
            return redirect(url_for('admin.manage_consultancies'))
        
        # Delete associated agents
        User.query.filter_by(consultancy_id=id, role='agent').delete()
        
        # Delete the hostel
        db.session.delete(consultancy)
        db.session.commit()
        
        flash('Hostel deleted successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting hostel: {str(e)}', 'error')
    
    return redirect(url_for('admin.manage_consultancies'))

@admin_bp.route('/students/add')
@login_required
@admin_required
def add_student_page():
    consultancies = Consultancy.query.filter_by(is_active=True).all()
    return render_template('admin/add_student.html', consultancies=consultancies)

@admin_bp.route('/students/add-single', methods=['POST'])
@login_required
@admin_required
def add_single_student():
    try:
        prn = request.form.get('prn').strip()
        full_name = request.form.get('full_name').strip()
        branch = request.form.get('branch').strip()
        email = request.form.get('email').strip()
        phone = request.form.get('phone').strip()
        hostel_id = int(request.form.get('hostel_id'))
        total_fees = float(request.form.get('total_fees'))
        
        # Check if student already exists
        existing_student = Student.query.filter_by(prn=prn).first()
        if existing_student:
            flash(f'Student with PRN {prn} already exists!', 'error')
            return redirect(url_for('admin.add_student_page'))
        
        # Get hostel
        hostel = Consultancy.query.get_or_404(hostel_id)
        
        # Create user
        user = User(
            username=prn,
            password=generate_password_hash(phone),
            email=email,
            role='student',
            consultancy_id=hostel_id
        )
        db.session.add(user)
        db.session.flush()
        
        # Create student
        student = Student(
            user_id=user.id,
            consultancy_id=hostel_id,
            prn=prn,
            full_name=full_name,
            branch=branch,
            email=email,
            phone=phone,
            total_fees=total_fees,
            fees_paid=0.0
        )
        db.session.add(student)
        db.session.commit()
        
        flash(f'Student {full_name} added successfully! Login: PRN={prn}, Password={phone}', 'success')
        return redirect(url_for('admin.add_student_page'))
        
    except Exception as e:
        db.session.rollback()
        flash(f'Error adding student: {str(e)}', 'error')
        return redirect(url_for('admin.add_student_page'))

@admin_bp.route('/students/upload', methods=['POST'])
@login_required
@admin_required
def upload_students():
    if 'file' not in request.files:
        return jsonify({'success': False, 'message': 'No file uploaded'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'success': False, 'message': 'No file selected'}), 400
    
    if file:
        filename = secure_filename(file.filename)
        filepath = os.path.join('static/uploads', filename)
        file.save(filepath)
        
        success, result = import_students_from_excel(filepath)
        
        # Clean up file
        os.remove(filepath)
        
        if success:
            return jsonify({
                'success': True,
                'message': f"Import complete! Success: {result['success']}, Failed: {result['failed']}",
                'details': result
            })
        else:
            return jsonify({'success': False, 'message': result}), 400
    
    return jsonify({'success': False, 'message': 'Invalid file'}), 400

@admin_bp.route('/students/filtered')
@login_required
@admin_required
def filtered_data():
    consultancy_id = request.args.get('consultancy_id', type=int)
    pending_filter = request.args.get('pending_filter', '')
    search = request.args.get('search', '')
    
    consultancies = Consultancy.query.filter_by(is_active=True).all()
    
    # Base query
    query = Student.query
    
    # Apply hostel filter
    if consultancy_id:
        query = query.filter_by(consultancy_id=consultancy_id)
    
    # Apply pending fee filter
    if pending_filter == 'has_pending':
        query = query.filter(Student.total_fees > Student.fees_paid)
    elif pending_filter == 'no_pending':
        query = query.filter(Student.total_fees <= Student.fees_paid)
    
    # Apply search filter
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            db.or_(
                Student.prn.like(search_term),
                Student.full_name.like(search_term),
                Student.email.like(search_term),
                Student.branch.like(search_term)
            )
        )
    
    students = query.all()
    
    return render_template('admin/filtered_data.html', 
                         students=students, 
                         consultancies=consultancies,
                         selected_consultancy=consultancy_id)

@admin_bp.route('/students/export')
@login_required
@admin_required
def export_students():
    consultancy_id = request.args.get('consultancy_id', type=int)
    
    if consultancy_id:
        students = Student.query.filter_by(consultancy_id=consultancy_id).all()
    else:
        students = Student.query.all()
    
    df = export_students_to_excel(students)
    
    output = BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Students')
    output.seek(0)
    
    return send_file(output, 
                    download_name='students_data.xlsx',
                    as_attachment=True,
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@admin_bp.route('/announcements')
@login_required
@admin_required
def announcements():
    announcements = Announcement.query.order_by(Announcement.created_at.desc()).all()
    return render_template('admin/announcements.html', announcements=announcements)

@admin_bp.route('/announcements/add', methods=['POST'])
@login_required
@admin_required
def add_announcement():
    message = request.form.get('message')
    
    announcement = Announcement(
        message=message,
        created_by=current_user.id,
        is_active=True
    )
    db.session.add(announcement)
    db.session.commit()
    
    flash('Announcement added successfully!', 'success')
    return redirect(url_for('admin.announcements'))

@admin_bp.route('/announcements/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def delete_announcement(id):
    announcement = Announcement.query.get_or_404(id)
    db.session.delete(announcement)
    db.session.commit()
    flash('Announcement deleted successfully!', 'success')
    return redirect(url_for('admin.announcements'))

@admin_bp.route('/payment-history')
@login_required
@admin_required
def payment_history():
    search = request.args.get('search', '')
    
    query = Transaction.query.join(Student)
    
    if search:
        query = query.filter(
            db.or_(
                Transaction.transaction_id.contains(search),
                Student.full_name.contains(search),
                Student.prn.contains(search)
            )
        )
    
    transactions = query.order_by(Transaction.payment_date.desc()).all()
    
    return render_template('admin/payment_history.html', 
                         transactions=transactions,
                         search=search)

@admin_bp.route('/payment-history/export')
@login_required
@admin_required
def export_payment_history():
    transactions = Transaction.query.order_by(Transaction.payment_date.desc()).all()
    df = export_transactions_to_excel(transactions)
    
    output = BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Transactions')
    output.seek(0)
    
    return send_file(output,
                    download_name='payment_history.xlsx',
                    as_attachment=True,
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@admin_bp.route('/students/update/<int:id>', methods=['POST'])
@login_required
@admin_required
def update_student(id):
    student = Student.query.get_or_404(id)
    
    try:
        # Get data from request
        data = request.get_json()
        
        # Log the change
        log_change(
            user_id=current_user.id,
            user_role='admin',
            action='update',
            table='students',
            record_id=student.id,
            changes=data
        )
        
        # Update student fields
        if 'prn' in data:
            student.prn = data['prn']
            student.user.username = data['prn']
        if 'full_name' in data:
            student.full_name = data['full_name']
        if 'branch' in data:
            student.branch = data['branch']
        if 'email' in data:
            student.email = data['email']
            student.user.email = data['email']
        if 'phone' in data:
            student.phone = data['phone']
            # Update password to new phone number
            from werkzeug.security import generate_password_hash
            student.user.password = generate_password_hash(data['phone'])
        if 'total_fees' in data:
            student.total_fees = float(data['total_fees'])
        if 'consultancy_id' in data:
            student.consultancy_id = int(data['consultancy_id'])
            student.user.consultancy_id = int(data['consultancy_id'])
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Student updated successfully',
            'student': {
                'id': student.id,
                'prn': student.prn,
                'full_name': student.full_name,
                'branch': student.branch,
                'email': student.email,
                'phone': student.phone,
                'total_fees': student.total_fees,
                'fees_paid': student.fees_paid,
                'fees_pending': student.fees_pending
            }
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 400

@admin_bp.route('/students/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def delete_student(id):
    student = Student.query.get_or_404(id)
    user = student.user
    
    try:
        # Log the deletion
        log_change(
            user_id=current_user.id,
            user_role='admin',
            action='delete',
            table='students',
            record_id=student.id,
            changes={'student_name': student.full_name, 'prn': student.prn}
        )
        
        db.session.delete(student)
        db.session.delete(user)
        db.session.commit()
        
        flash('Student deleted successfully!', 'success')
        return jsonify({'success': True, 'message': 'Student deleted successfully'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 400

def log_change(user_id, user_role, action, table, record_id, changes):
    """Log changes to database"""
    from models.transaction import ChangeLog
    from datetime import datetime
    import json
    
    try:
        log_entry = ChangeLog(
            user_id=user_id,
            user_role=user_role,
            action=action,
            table_name=table,
            record_id=record_id,
            changes=json.dumps(changes),
            timestamp=datetime.utcnow()
        )
        db.session.add(log_entry)
        db.session.commit()
    except:
        pass  # Don't fail if logging fails