---
# ======== IDENTITY ========
slug: city-dental                # stable id, never change after go-live
name: City Dental Clinic
name_ar: عيادة سيتي لطب الأسنان
vertical: clinic                 # clinic | barber | salon | repair | other
timezone: Asia/Amman
wa_display_number: "+962790000001"
owner_wa: "+962795555555"        # staff number: escalations + '#' commands
phone_public: "06 7100 200"      # told to customers for urgent calls
# ======== BOOKING SETTINGS ========
slot_granularity_min: 30         # slots start every N minutes
min_lead_min: 60                 # no booking sooner than N minutes from now
max_horizon_days: 30
reminder_24h: true
reminder_2h: true
# ======== HOURS ========
# weekdays: sun mon tue wed thu fri sat. Multiple ranges = split shifts.
hours:
  sun: ["09:00-13:00", "15:00-19:00"]
  mon: ["09:00-13:00", "15:00-19:00"]
  tue: ["09:00-13:00", "15:00-19:00"]
  wed: ["09:00-13:00", "15:00-19:00"]
  thu: ["09:00-14:00"]
  fri: []                        # closed
  sat: ["10:00-16:00"]
# Date-specific overrides. closed:true or special open ranges.
exceptions:
  - date: 2026-08-14
    closed: true
    reason_ar: عطلة رسمية
  - date: 2026-08-20
    open: ["09:00-12:00"]
    reason_ar: دوام جزئي
# ======== SERVICES ========
# key: stable identifier for sync (rename `name` freely, never `key`).
# duration_min is REQUIRED for bookable services — the scheduler runs on it.
# price omitted or null → bot says "حسب الحالة، الدكتور بحدد".
services:
  - key: checkup
    name: Checkup & Consultation
    name_ar: كشفية ومعاينة
    duration_min: 30
    price_jod: 15
  - key: cleaning
    name: Teeth Cleaning
    name_ar: تنظيف أسنان
    duration_min: 45
    price_jod: 25
  - key: whitening
    name: Whitening
    name_ar: تبييض
    duration_min: 60
    price_jod: 120
  - key: filling
    name: Filling
    name_ar: حشوة
    duration_min: 45
    price_jod: null
  - key: braces-consult
    name: Braces Consultation
    name_ar: استشارة تقويم
    duration_min: 30
    price_jod: 20
    bookable: true
---
# About
عيادة سيتي لطب الأسنان في إربد — شارع الجامعة، مقابل البنك العربي، الطابق
الثاني. د. أحمد خالد، خبرة ١٥ سنة، تخصص علاج عصب وتجميل أسنان.
موقعنا على الخرائط: https://maps.app.goo.gl/example

# Policies
- الإلغاء أو التعديل قبل الموعد بـ ٤ ساعات على الأقل، بدون أي رسوم.
- التأخير أكثر من ١٥ دقيقة ممكن يتحول الموعد تلقائياً.
- الدفع كاش أو كليك (CliQ) بعد الجلسة.

# FAQ
**بتقبلوا تأمين؟** نعم — نقابة المهندسين، نقابة المعلمين، والضمان. جيب
البطاقة معك.
**في موقف سيارات؟** نعم، موقف المبنى مجاني لمراجعين العيادة.
**التبييض بوجع؟** حساسية خفيفة ليوم أو يومين طبيعية وبتروح لحالها.
**بتعالجوا أطفال؟** نعم من عمر ٤ سنوات وفوق.

# Notes for the assistant
- لا تعطي أي رأي طبي أو تشخيص إطلاقاً — حوّل للدكتور.
- إذا حكى المريض عن ألم شديد أو طوارئ: أعطه رقم العيادة فوراً وصعّد.
- العروض الموسمية بتنحط هون وقت ما تصير — إذا مافي شي مكتوب، مافي عروض.
