from flask import Blueprint, render_template, request, jsonify, session
from flask_login import login_required, current_user
from utils.decorators import student_required
from flask import redirect, url_for, flash
from utils.payment_gateway import PaymentGateway, generate_transaction_id
from models.database import db
from models.student import Student
from models.transaction import Transaction, Announcement
from config import Config
import random

student_bp = Blueprint('student', __name__)

@student_bp.route('/dashboard')
@login_required
@student_required
def dashboard():
    student = Student.query.filter_by(user_id=current_user.id).first_or_404()
    
    stats = {
        'total_fees': student.total_fees,
        'fees_paid': student.fees_paid,
        'fees_pending': student.fees_pending
    }
    
    # Get active announcements
    announcements = Announcement.query.filter_by(is_active=True).order_by(Announcement.created_at.desc()).all()
    
    return render_template('student/dashboard.html', 
                         student=student, 
                         stats=stats,
                         announcements=announcements)

@student_bp.route('/pay-fees')
@login_required
@student_required
def pay_fees():
    student = Student.query.filter_by(user_id=current_user.id).first_or_404()
    consultancy = student.consultancy
    
    return render_template('student/pay_fees.html', 
                         student=student,
                         consultancy=consultancy)

@student_bp.route('/create-payment-order', methods=['POST'])
@login_required
@student_required
def create_payment_order():
    data = request.get_json()
    amount = float(data.get('amount', 0))
    
    student = Student.query.filter_by(user_id=current_user.id).first_or_404()
    consultancy = student.consultancy
    
    # Initialize payment gateway with consultancy credentials
    pg = PaymentGateway(
        consultancy.payment_gateway_id or Config.RAZORPAY_KEY_ID,
        consultancy.payment_gateway_key or Config.RAZORPAY_KEY_SECRET
    )
    
    # Create order
    success, result = pg.create_order(amount)
    
    if success:
        return jsonify({
            'success': True,
            'order_id': result['id'],
            'amount': result['amount'],
            'currency': result['currency'],
            'key_id': consultancy.payment_gateway_id or Config.RAZORPAY_KEY_ID
        })
    else:
        return jsonify({'success': False, 'message': result}), 400

@student_bp.route('/verify-payment', methods=['POST'])
@login_required
@student_required
def verify_payment():
    data = request.get_json()
    
    student = Student.query.filter_by(user_id=current_user.id).first_or_404()
    consultancy = student.consultancy
    
    # Initialize payment gateway
    pg = PaymentGateway(
        consultancy.payment_gateway_id or Config.RAZORPAY_KEY_ID,
        consultancy.payment_gateway_key or Config.RAZORPAY_KEY_SECRET
    )
    
    # Verify payment
    is_valid = pg.verify_payment(
        data.get('order_id'),
        data.get('payment_id'),
        data.get('signature')
    )
    
    if is_valid:
        # Create transaction record
        transaction = Transaction(
            transaction_id=generate_transaction_id(),
            student_id=student.id,
            consultancy_id=consultancy.id,
            amount=data.get('amount') / 100,  # Convert from paise to rupees
            payment_method='razorpay',
            status='completed',
            gateway_response=str(data)
        )
        db.session.add(transaction)
        
        # Update student fees
        student.fees_paid += transaction.amount
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Payment successful!',
            'transaction_id': transaction.transaction_id
        })
    else:
        return jsonify({'success': False, 'message': 'Payment verification failed'}), 400

@student_bp.route('/transaction-history')
@login_required
@student_required
def transaction_history():
    student = Student.query.filter_by(user_id=current_user.id).first_or_404()
    transactions = Transaction.query.filter_by(student_id=student.id).order_by(Transaction.payment_date.desc()).all()
    
    return render_template('student/transaction_history.html', 
                         transactions=transactions,
                         student=student)

@student_bp.route('/change-password', methods=['GET', 'POST'])
@login_required
@student_required
def change_password():
    from werkzeug.security import check_password_hash, generate_password_hash
    from flask import flash
    
    student = Student.query.filter_by(user_id=current_user.id).first_or_404()
    
    if request.method == 'POST':
        current_password = request.form.get('current_password')
        new_password = request.form.get('new_password')
        confirm_password = request.form.get('confirm_password')
        otp = request.form.get('otp')
        
        # Verify current password
        if not check_password_hash(current_user.password, current_password):
            flash('Current password is incorrect', 'error')
            return redirect(url_for('student.change_password'))
        
        # Verify new passwords match
        if new_password != confirm_password:
            flash('New passwords do not match', 'error')
            return redirect(url_for('student.change_password'))
        
        # Verify OTP
        if 'password_change_otp' not in session or session['password_change_otp'] != otp:
            flash('Invalid or expired OTP', 'error')
            return redirect(url_for('student.change_password'))
        
        # Update password
        current_user.password = generate_password_hash(new_password)
        db.session.commit()
        
        # Clear OTP from session
        session.pop('password_change_otp', None)
        
        flash('Password changed successfully!', 'success')
        return redirect(url_for('student.dashboard'))
    
    return render_template('student/change_password.html', student=student)

@student_bp.route('/send-otp', methods=['POST'])
@login_required
@student_required
def send_otp():
    """Generate and 'send' OTP (in real app, would send via SMS/Email)"""
    student = Student.query.filter_by(user_id=current_user.id).first_or_404()
    
    # Generate 6-digit OTP
    otp = str(random.randint(100000, 999999))
    
    # Store OTP in session (in production, you'd send via SMS/Email)
    session['password_change_otp'] = otp
    
    # In a real application, you would send this OTP via:
    # - SMS to student.phone
    # - Email to student.email
    # For now, we'll just return it in the response for testing
    
    return jsonify({
        'success': True,
        'message': f'OTP sent to your phone ({student.phone}) and email ({student.email})',
        'otp': otp  # REMOVE THIS IN PRODUCTION - only for testing
    })