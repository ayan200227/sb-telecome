# বাংলা QR পেমেন্ট — SB TELECOME

## লক্ষ্য

পেমেন্ট স্ক্রিন, ইনভয়েস, নির্দেশনা ও রসিদ বাংলায় থাকবে। গ্রাহক QR স্ক্যান করে পেমেন্ট পেজ/ইনভয়েস খুলতে পারবেন। বাংলাদেশের payment methods এক extensible gateway layer-এ থাকবে:

- bKash, Nagad, Rocket, upay এবং অন্যান্য MFS
- Bangla QR / merchant QR (provider/acquirer-সমর্থিত)
- ব্যাংক ইন্টারনেট ব্যাংকিং, কার্ড (Visa/Mastercard/Amex)
- payment link ও manual transfer reference (শুধু pending verification)

## নিরাপত্তা ও payment lifecycle

1. Backend server amount (BDT/paisa), invoice reference, tenant, customer এবং expiry নির্ধারণ করবে।
2. QR-এ কেবল server-generated HTTPS checkout URL বা provider-issued QR payload থাকবে; কখনও password, PIN, OTP, API secret বা card data নয়।
3. গ্রাহক provider checkout/QR-এ পেমেন্ট করবেন।
4. Backend provider-এর official signed callback/webhook যাচাই করবে; callback-এর signature, merchant, invoice, amount, currency এবং status মিলিয়ে নেবে।
5. Provider transaction ID-তে unique idempotency constraint থাকবে; একই callback বারবার এলে duplicate recharge/voucher তৈরি হবে না।
6. যাচাই না হওয়া payment pending থাকবে। Screenshot, browser redirect, SMS text বা user-entered transaction ID-কে paid ধরা যাবে না।
7. Verified paid status-এর পরেই plan/voucher activation হবে। Failed/expired/refunded states ও audit log রাখা হবে।

## QR modes

- **Dynamic checkout QR (প্রস্তাবিত):** প্রতিটি invoice-এর জন্য backend/provider তৈরি QR; amount ও invoice নির্দিষ্ট।
- **Merchant static QR:** provider/acquirer-এর অনুমোদিত merchant QR; payment reference ও amount match করে server-side confirmation লাগবে।
- **Manual transfer:** বাংলা নির্দেশনা ও transaction reference form; যাচাই না হওয়া পর্যন্ত pending।

## বাস্তব পেমেন্ট চালু করার শর্ত

Provider-wise official merchant account/API access, webhook signing details, sandbox credentials এবং provider acceptance tests প্রয়োজন। এগুলো ছাড়া QR/checkout UI বা test mode তৈরি করা যায়, কিন্তু live payment নেওয়া বা auto-activate দাবি করা যাবে না।

## Bangla UI labels

- পেমেন্ট করুন
- QR কোড স্ক্যান করুন
- পেমেন্টের পর ফিরে আসুন
- ইনভয়েস নম্বর
- পেমেন্টের পরিমাণ (৳)
- যাচাই হচ্ছে
- পেমেন্ট সফল
- পেমেন্ট ব্যর্থ / মেয়াদ শেষ
- লেনদেনের রসিদ
- Transaction ID


## Backend scaffold (development only)

The API now includes:
- Admin-only `POST /payments/intents` to create a pending BDT payment invoice.
- Public `GET /payments/{invoice_ref}` to read minimal invoice state.
- Provider-neutral `POST /payments/{provider}/webhook` callback endpoint with HMAC-SHA256 signature verification, amount/provider matching, unique transaction ID and idempotent paid callback replay.
- Payment ledger model plus Alembic revision `0002_payment_intents`; the migration checks if the table already exists because the legacy `0001_initial` bootstrap uses ORM metadata.

Set a unique `PAYMENT_WEBHOOK_SECRET` (minimum 32 characters) in the protected backend environment to enable the generic callback scaffold. Callback signature is lowercase hex HMAC-SHA256 over the UTF-8 canonical string:
`invoice_ref|transaction_id|amount_paisa|status`
with status exactly `paid`, `failed`, or `expired`. Never expose this secret in browser code or logs.

**Not yet live-ready:** this generic HMAC scheme is a development/test adapter, not the official signature or transaction-verification procedure for bKash, Nagad, Rocket, upay, Bangla QR acquirers, banks, or card processors. Implement and test a separate official provider adapter for each merchant API. No QR payment screen or router recharge should treat a generic callback as provider proof until the real adapter verifies provider-side transaction status and amount.
