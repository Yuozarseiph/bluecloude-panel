# Hosting Panel Go — Foundation v0.2.0

نسخه آزمایشی فاز صفر. API و Agent هر دو Go هستند؛ UI همان React/Vite/Tailwind/Lucide است و بعد از Build داخل باینری API قرار می‌گیرد. PHP، Laravel، Composer و وب‌سرور مستقل برای خود پنل لازم نیست. فعلاً فقط داشبورد اتصال و Ping واقعی Agent فعال هستند؛ ورود، کاربران و دامنه‌ها در فاز ۱ قرار دارند.

## نصب روی Ubuntu 24.04 LTS تمیز

پیش‌نیاز: ۲ vCPU، ۴ گیگ رم، ۴۰ گیگ دیسک، اینترنت، sudo و systemd. فقط محیط آزمایشی. بسته ZIP را در یک پوشه خالی استخراج کنید و از Root پروژه اجرا کنید:

```bash
sudo bash installer/install.sh
```

پورت پیش‌فرض 8443 است (`sudo PANEL_PORT=9443 bash installer/install.sh` برای نصب اولیه با پورت دیگر). نصب‌کننده Go و Node 22 و وابستگی‌های UI را برای Build دریافت می‌کند؛ Node موقت است. هیچ PHP، Nginx یا MariaDB در این فاز نصب نمی‌شود. در صورت شکست، فایل‌ها و سرویس‌های پنل تا حد امکان پاک می‌شوند؛ بسته‌های APT باقی می‌مانند. نصب مجدد موفق فقط وضعیت نسخه موجود را چک می‌کند. ارتقا/حذف هنوز پیاده نشده؛ از Checkpoint استفاده کنید.

## تست جدا از Build

```bash
sudo bash tests/test-vm.sh
/opt/hosting-panel/current/bin/panel-cli status
```

از ویندوز، گزینه 3 یا 4 ابزار Panel-SSH.bat یا دستور `ssh -L 8443:127.0.0.1:8443 yousef@192.168.250.10` را اجرا کنید. در مرورگر `https://localhost:8443` را باز کنید. گواهی self-signed است؛ فقط برای محیط تست با بررسی fingerprint از آن استفاده کنید. در VM:

```bash
openssl x509 -in /etc/hosting-panel/tls/cert.pem -noout -fingerprint -sha256
```

پورت پنل فقط روی 127.0.0.1 است؛ هیچ قانون UFW تغییر نمی‌کند. پنل فاقد احراز هویت است؛ به شبکه عمومی عرضه نشود.

## توسعه محلی (کاربر غیر root)

از Root پروژه با Go 1.22+ و Node 22.12+:

```bash
bash installer/build.sh
bash tests/test-local.sh
(cd panel-ui && npm test)
```

در ترمینال‌های جداگانه:

```bash
mkdir -p -m 700 "$HOME/.hosting-panel-dev"
go run ./panel-agent/cmd/panel-agent --contracts contracts/agent/v1 --socket "$HOME/.hosting-panel-dev/agent.sock"
```

```bash
go run ./panel-api/cmd/panel-api --dev-http --port 8000 --socket "$HOME/.hosting-panel-dev/agent.sock"
```

```bash
cd panel-ui
npm run dev
```

UI توسعه: http://127.0.0.1:5173. برای E2E روی VM نصب‌شده و در محیط دارای Node: `cd panel-ui && npm install && npx playwright install chromium && npm run test:e2e`. تست‌ها مستقل از Build هستند. برای کار با پورت متفاوت، PANEL_E2E_URL را تنظیم کنید.

## مسیرهای نصب

- `/opt/hosting-panel/current/bin/` — panel-api، panel-agent و panel-cli
- `/opt/hosting-panel/releases/0.2.0/` — نسخه نصب شده و lockfile ثبت‌شده در build-manifest
- `/etc/hosting-panel/` — کانفیگ پورت و TLS
- `/run/hosting-panel/agent.sock` — Unix socket با مجوز 0660

```bash
sudo systemctl status hosting-panel-api.service hosting-panel-agent.socket hosting-panel-agent.service --no-pager
sudo journalctl -u hosting-panel-api.service -u hosting-panel-agent.service -n 100 --no-pager
```

`docs/test-report.md` وضعیت واقعی تست‌ها را ثبت می‌کند. فاز ۱ بعد از تایید فاز صفر آغاز می‌شود. در این نسخه ابزارها و وابستگی‌ها برای توسعه محلی‌اند و هنوز release امضاشده، lockfile بررسی‌شده، و نصب بدون Build ارائه نشده‌اند.
