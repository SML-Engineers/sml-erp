from django.db import migrations

# Segregation of duties on payments (rule 5, spec 1.1; owner's retest, Round 5, 16 Dec 2026).
# The database now also refuses a payment recorded by the person who made the voucher or who
# submitted or approved it at any level. The rest of the payment lock is unchanged.

FORWARD = r"""
CREATE OR REPLACE FUNCTION payments_check_voucher() RETURNS trigger AS $$
DECLARE
  v_status TEXT;
  v_total NUMERIC;
  v_paid NUMERIC;
BEGIN
  SELECT status, total_amount INTO v_status, v_total
    FROM vouchers_voucher WHERE id = NEW.voucher_id FOR UPDATE;
  IF v_status IS NULL OR v_status NOT IN ('director_approved', 'partly_paid') THEN
    RAISE EXCEPTION 'Voucher % is not approved by the Director', NEW.voucher_id
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.cancelled THEN
    RAISE EXCEPTION 'A payment cannot be entered as cancelled'
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF EXISTS (
    SELECT 1 FROM vouchers_vouchercancellation c
    WHERE c.voucher_id = NEW.voucher_id AND c.status = 'pending'
  ) THEN
    RAISE EXCEPTION 'A cancellation of voucher % is waiting for the Director', NEW.voucher_id
      USING ERRCODE = 'restrict_violation';
  END IF;
  -- Rule 5: whoever made the voucher, or submitted or approved it, never pays it.
  IF EXISTS (
    SELECT 1 FROM vouchers_voucher v
     WHERE v.id = NEW.voucher_id AND v.created_by_id = NEW.created_by_id
  ) OR EXISTS (
    SELECT 1 FROM core_approvallog a
     WHERE a.document_type = 'voucher' AND a.document_id = NEW.voucher_id
       AND a.user_id = NEW.created_by_id AND a.action IN ('submit', 'approve')
  ) THEN
    RAISE EXCEPTION 'The person who made or approved voucher % cannot pay it', NEW.voucher_id
      USING ERRCODE = 'restrict_violation';
  END IF;
  SELECT COALESCE(SUM(amount), 0) INTO v_paid
    FROM payments_supplierpayment
   WHERE voucher_id = NEW.voucher_id AND NOT cancelled;
  IF v_paid + NEW.amount > v_total THEN
    RAISE EXCEPTION 'Payment exceeds the approved amount'
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

BACKWARD = r"""
CREATE OR REPLACE FUNCTION payments_check_voucher() RETURNS trigger AS $$
DECLARE
  v_status TEXT;
  v_total NUMERIC;
  v_paid NUMERIC;
BEGIN
  SELECT status, total_amount INTO v_status, v_total
    FROM vouchers_voucher WHERE id = NEW.voucher_id FOR UPDATE;
  IF v_status IS NULL OR v_status NOT IN ('director_approved', 'partly_paid') THEN
    RAISE EXCEPTION 'Voucher % is not approved by the Director', NEW.voucher_id
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.cancelled THEN
    RAISE EXCEPTION 'A payment cannot be entered as cancelled'
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF EXISTS (
    SELECT 1 FROM vouchers_vouchercancellation c
    WHERE c.voucher_id = NEW.voucher_id AND c.status = 'pending'
  ) THEN
    RAISE EXCEPTION 'A cancellation of voucher % is waiting for the Director', NEW.voucher_id
      USING ERRCODE = 'restrict_violation';
  END IF;
  SELECT COALESCE(SUM(amount), 0) INTO v_paid
    FROM payments_supplierpayment
   WHERE voucher_id = NEW.voucher_id AND NOT cancelled;
  IF v_paid + NEW.amount > v_total THEN
    RAISE EXCEPTION 'Payment exceeds the approved amount'
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0003_withholding_tax"),
        ("core", "0001_initial"),
    ]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
