from decimal import Decimal

from flask_wtf import FlaskForm
from wtforms import (BooleanField, DecimalField, EmailField, HiddenField, IntegerField,
                     PasswordField, SelectField, StringField, TextAreaField)
from wtforms.validators import (DataRequired, Email, EqualTo, Length, NumberRange, Optional,
                                ValidationError)

from .models import Order, Plan
from .services.phone import InvalidPhone, normalize_safaricom


class SafaricomPhone:
    def __call__(self, form, field):
        if not field.data and not field.flags.required:
            return
        try:
            field.normalized = normalize_safaricom(field.data)
        except InvalidPhone as exc:
            raise ValidationError(str(exc))


class CheckoutForm(FlaskForm):
    plan_id = HiddenField(validators=[DataRequired()])
    recipient_phone = StringField("Number to receive the plan",
                                  validators=[DataRequired(message="Enter the number that should get the plan."),
                                              SafaricomPhone()])
    payer_phone = StringField("M-PESA number to pay from",
                              validators=[DataRequired(message="Enter the M-PESA number that will pay."),
                                          SafaricomPhone()])


class TrackOrderForm(FlaskForm):
    reference = StringField("Order reference", validators=[DataRequired(), Length(min=6, max=16)])
    phone = StringField("Phone number used on the order", validators=[DataRequired(), SafaricomPhone()])


class RegisterForm(FlaskForm):
    full_name = StringField("Full name", validators=[DataRequired(), Length(max=120)])
    email = EmailField("Email", validators=[DataRequired(), Email(), Length(max=190)])
    phone = StringField("Safaricom number (optional)", validators=[Optional(), SafaricomPhone()])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm = PasswordField("Confirm password",
                            validators=[DataRequired(), EqualTo("password", message="Passwords do not match.")])


class LoginForm(FlaskForm):
    # No format check here: login only has to match a stored account.
    email = EmailField("Email", validators=[DataRequired(), Length(max=190)])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Keep me signed in")


class ChangePasswordForm(FlaskForm):
    current = PasswordField("Current password", validators=[DataRequired()])
    password = PasswordField("New password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm = PasswordField("Confirm new password",
                            validators=[DataRequired(), EqualTo("password", message="Passwords do not match.")])


def whole_shillings(form, field):
    if field.data is not None and Decimal(field.data) != Decimal(field.data).to_integral_value():
        raise ValidationError("M-PESA only accepts whole shillings. Remove the cents.")


class PlanForm(FlaskForm):
    name = StringField("Plan name", validators=[DataRequired(), Length(max=120)])
    plan_type = SelectField("Type", choices=Plan.TYPES, validators=[DataRequired()])
    category = SelectField("Validity group", choices=Plan.CATEGORIES, validators=[DataRequired()])
    quantity = IntegerField("Amount", validators=[DataRequired(), NumberRange(min=1, max=10_000_000)],
                            description="Data: megabytes (1GB = 1024). Minutes: number of minutes. SMS: number of messages.")
    validity_hours = IntegerField("Validity (hours)", validators=[DataRequired(), NumberRange(min=1, max=24 * 366)],
                                  description="24 = 1 day, 168 = 7 days, 720 = 30 days")
    price = DecimalField("Price (KES)", places=0,
                         validators=[DataRequired(), NumberRange(min=1, max=150000), whole_shillings])
    description = TextAreaField("Short description", validators=[Optional(), Length(max=255)])
    sort_order = IntegerField("Display order", default=0, validators=[Optional(), NumberRange(min=0, max=9999)])
    is_active = BooleanField("Visible to customers", default=True)


class FulfilmentForm(FlaskForm):
    status = SelectField("Delivery status", choices=[
        (Order.FUL_QUEUED, "Queued"),
        (Order.FUL_DELIVERED, "Delivered"),
        (Order.FUL_FAILED, "Failed"),
        (Order.FUL_REFUNDED, "Refunded"),
    ])
    note = StringField("Note (shown to the customer)", validators=[Optional(), Length(max=255)])


class ConfirmForm(FlaskForm):
    """Empty form used for CSRF-protected POST buttons."""
