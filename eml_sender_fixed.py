import tkinter as tk
from tkinter import filedialog, scrolledtext, ttk
import os
import asyncio
import threading
import re
import csv
import sys
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone
from aiosmtplib import SMTP, SMTPException
import itertools
import logging

CHUNK_DELAY = 0.2
MAX_LOG_LINES = 500
MAX_CONCURRENCY = 50

class EmailSenderGUI:
    def __init__(self, root):
        # 로거 레벨 강제 설정: 디버그성 프로토콜 로그 억제
        logging.getLogger('aiosmtplib').setLevel(logging.WARNING)
        logging.getLogger('asyncio').setLevel(logging.WARNING)

        self.root = root
        self.root.title("📦 Chunked EML 발송기 - Rebuild")
        self.root.geometry("900x920")
        self.stop_requested = False
        self.pause_requested = False
        self.sent_set = set()
        self.success_count = 0
        self.fail_count = 0
        self.total_count = 0

        exe_dir = os.path.dirname(sys.argv[0])
        self.fail_log_path = os.path.join(exe_dir, "fail_log.csv")
        # 초기 실패 로그 파일(헤더)
        try:
            with open(self.fail_log_path, "w", newline='', encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["eml_file", "recipient", "sender", "reason"])
        except Exception:
            pass

        self._build_widgets()

    def _build_widgets(self):
        row = 0
        def label(text): return tk.Label(self.root, text=text, anchor="w")

        label("🏠 EML 루트 디렉토리").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.dir_entry = tk.Entry(self.root, width=60)
        self.dir_entry.grid(row=row, column=1, padx=5)
        tk.Button(self.root, text="찾기", command=self.browse_folder).grid(row=row, column=2, padx=5)
        row += 1

        label("📦 Chunk 크기").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.chunk_size_entry = tk.Entry(self.root, width=10)
        self.chunk_size_entry.insert(0, "30")
        self.chunk_size_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        # 수신자/발신자 동작 옵션 묶음
        self.sequential_recipient_var = tk.BooleanVar(value=True)
        self.sequential_sender_var = tk.BooleanVar(value=True)
        tk.Checkbutton(self.root, text="수신자 발송 옵션(체크: 순차, 해제: 일괄)", variable=self.sequential_recipient_var).grid(row=row, column=0, columnspan=2, sticky="w", padx=10)
        row += 1
        tk.Checkbutton(self.root, text="송신자 발송 옵션(체크: 순차, 해제: 일괄)", variable=self.sequential_sender_var).grid(row=row, column=0, columnspan=2, sticky="w", padx=10)
        row += 1

        label("🔁 분당 발송건수").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.rate_entry = tk.Entry(self.root, width=10)
        self.rate_entry.insert(0, "120")  # default 120 per minute
        self.rate_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        label("🌐 SMTP 호스트").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.smtp_host_entry = tk.Entry(self.root, width=60)
        self.smtp_host_entry.insert(0, "localhost")
        self.smtp_host_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        label("📮 SMTP 포트").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.smtp_port_entry = tk.Entry(self.root, width=10)
        self.smtp_port_entry.insert(0, "25")
        self.smtp_port_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        self.no_login_var = tk.BooleanVar(value=False)
        tk.Checkbutton(self.root, text="로그인 없이 발송", variable=self.no_login_var, command=self.toggle_login_fields).grid(row=row, column=0, columnspan=2, sticky="w", padx=10)
        row += 1
        # SSL 인증서 검증 생략 옵션 (자체 서명용)
        self.skip_cert_var = tk.BooleanVar(value=False)
        tk.Checkbutton(self.root, text="🔓 SSL 인증서 검증 생략", variable=self.skip_cert_var).grid(row=row, column=0, columnspan=2, sticky="w", padx=10)
        row += 1

        label("📧 SMTP 유저").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.smtp_user_entry = tk.Entry(self.root, width=60)
        self.smtp_user_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        label("🔐 SMTP 패스워드").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.smtp_pass_entry = tk.Entry(self.root, show="*", width=60)
        self.smtp_pass_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        label("📩 고정 발신자").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.sender_entry = tk.Entry(self.root, width=60)
        self.sender_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        label("📩 고정 수신자").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.recipient_entry = tk.Entry(self.root, width=60)
        self.recipient_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        label("📩 CC").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.cc_entry = tk.Entry(self.root, width=60)
        self.cc_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        label("📩 BCC").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.bcc_entry = tk.Entry(self.root, width=60)
        self.bcc_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        label("🔁 반복").grid(row=row, column=0, sticky="w", padx=10, pady=5)
        self.repeat_entry = tk.Entry(self.root, width=10)
        self.repeat_entry.insert(0, "1")
        self.repeat_entry.grid(row=row, column=1, sticky="w", padx=5)
        row += 1

        self.send_button = tk.Button(self.root, text="🚀 발송 시작", command=self.start_sending)
        self.send_button.grid(row=row, column=0, pady=10)
        self.stop_button = tk.Button(self.root, text="🛑 정지", command=self.stop_sending, state=tk.DISABLED)
        self.stop_button.grid(row=row, column=1, pady=10)
        self.pause_button = tk.Button(self.root, text="⏸️ 일시정지", command=self.pause_sending)
        self.pause_button.grid(row=row, column=2, pady=10)
        row += 1

        self.progress = ttk.Progressbar(self.root, length=800, mode='determinate')
        self.progress.grid(row=row, column=0, columnspan=3, padx=10, pady=8)
        row += 1

        self.status_label = tk.Label(self.root, text="✅ 0  ❌ 0")
        self.status_label.grid(row=row, column=0, columnspan=3, padx=10)
        row += 1

        self.log_text = scrolledtext.ScrolledText(self.root, width=110, height=22)
        self.log_text.grid(row=row, column=0, columnspan=3, padx=10, pady=10)

    def toggle_login_fields(self):
        state = tk.DISABLED if self.no_login_var.get() else tk.NORMAL
        self.smtp_user_entry.config(state=state)
        self.smtp_pass_entry.config(state=state)

    def browse_folder(self):
        d = filedialog.askdirectory()
        if d:
            self.dir_entry.delete(0, tk.END)
            self.dir_entry.insert(0, d)

    def log(self, message):
        self.log_text.insert(tk.END, message + '\n')
        # 로그 라인 제한 유지
        lines = int(self.log_text.index('end-1c').split('.')[0])
        if lines > MAX_LOG_LINES:
            # 제거: 가장 오래된 100 라인 제거
            try:
                self.log_text.delete("1.0", f"{lines - (MAX_LOG_LINES - 100)}.0")
            except Exception:
                pass
        self.log_text.see(tk.END)

    def update_status(self):
        self.status_label.config(text=f"✅ {self.success_count}  ❌ {self.fail_count}")
        self.root.update_idletasks()

    def start_sending(self):
        self.stop_requested = False
        self.pause_requested = False
        self.sent_set.clear()
        self.success_count = 0
        self.fail_count = 0
        self.total_count = 0
        self.progress['value'] = 0
        self.update_status()
        self.send_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        threading.Thread(target=self.run_async_loop, daemon=True).start()

    def stop_sending(self):
        self.stop_requested = True
        self.log("🛑 사용자 중지 요청!")

    def pause_sending(self):
        self.pause_requested = not self.pause_requested
        if self.pause_requested:
            self.log("⏸️ 일시정지 요청")
            self.pause_button.config(text="▶️ 재개")
        else:
            self.log("▶️ 재개")
            self.pause_button.config(text="⏸️ 일시정지")

    def run_async_loop(self):
        try:
            asyncio.run(self.send_emails_async())
        except Exception as e:
            import traceback
            self.log(f"❗ 실행 중 예외: {e}")
            self.log(traceback.format_exc())
        finally:
            try:
                self.send_button.config(state=tk.NORMAL)
                self.stop_button.config(state=tk.DISABLED)
            except Exception:
                pass

    def find_eml_files(self, root_dir):
        for subdir, _, files in os.walk(root_dir):
            for file in files:
                if file.lower().endswith('.eml'):
                    yield os.path.join(subdir, file)

    def patch_headers(self, eml_text: str, from_addr: str, to_addr: str, cc_addr: str = None) -> str:
        # Normalize line endings
        text = eml_text.replace('\r\n', '\n').replace('\r', '\n')
        # Split headers/body
        if '\n\n' in text:
            header_part, body = text.split('\n\n', 1)
        else:
            header_part, body = text, ''

        # Parse header blocks (preserve folded lines)
        lines = header_part.split('\n')
        blocks = []
        cur = []
        for ln in lines:
            if ln.startswith(' ') or ln.startswith('\t'):
                if cur:
                    cur.append(ln)
                else:
                    # continuation without a header: keep as-is
                    cur = [ln]
            else:
                if cur:
                    blocks.append(cur)
                cur = [ln]
        if cur:
            blocks.append(cur)

        # Remove existing Date/From/To/Cc headers (case-insensitive)
        skip = {'date', 'from', 'to', 'cc'}
        filtered = []
        for blk in blocks:
            first = blk[0]
            if ':' in first:
                name = first.split(':', 1)[0].strip().lower()
            else:
                name = ''
            if name in skip:
                continue
            filtered.extend(blk)

        # Prepare new headers (Date, From, To, Cc) and place at top
        adjusted_time = datetime.now(timezone.utc)
        date_str = format_datetime(adjusted_time)
        new_headers = []
        new_headers.append(f"Date: {date_str}")
        if from_addr:
            new_headers.append(f"From: {from_addr}")
        if to_addr:
            new_headers.append(f"To: {to_addr}")
        if cc_addr:
            new_headers.append(f"Cc: {cc_addr}")

        final_headers = new_headers + filtered
        final_text = '\n'.join(final_headers)
        if body:
            final_text = final_text + '\n\n' + body

        return final_text

    async def send_emails_async(self):
        async def inner():
            root_dir = self.dir_entry.get().strip()
            # Debug 초기 상태
            self.log(f"[DEBUG] root_dir='{root_dir}', exists={os.path.isdir(root_dir)}")

            try:
                repeat_count = max(1, int(self.repeat_entry.get()))
            except Exception:
                repeat_count = 1
            try:
                rate_per_min = max(1, float(self.rate_entry.get()))
            except Exception:
                rate_per_min = 60.0
            per_send_delay = 60.0 / rate_per_min if rate_per_min > 0 else 0.0

            smtp_hosts = [h.strip() for h in self.smtp_host_entry.get().split(',') if h.strip()]
            try:
                smtp_port = int(self.smtp_port_entry.get())
            except Exception:
                smtp_port = 25
            use_login = not self.no_login_var.get()
            smtp_user = self.smtp_user_entry.get().strip()
            smtp_pass = self.smtp_pass_entry.get().strip()

            fixed_senders = [s.strip() for s in self.sender_entry.get().split(',') if s.strip()]
            fixed_recipients = [r.strip() for r in self.recipient_entry.get().split(',') if r.strip()]
            fixed_cc = self.cc_entry.get().strip()
            fixed_bcc = self.bcc_entry.get().strip()

            if not root_dir or not os.path.isdir(root_dir):
                self.log("⚠ EML 루트가 비어있거나 잘못되었습니다.")
                return
            if not smtp_hosts:
                self.log("⚠ SMTP 호스트가 없습니다.")
                return
            # recipients can be empty — but then nothing to send
            if not fixed_recipients:
                self.log("⚠ 수신자 항목이 비어 있습니다.")
                return

            # chunk size
            try:
                chunk_size = max(1, int(self.chunk_size_entry.get()))
            except Exception:
                chunk_size = 30

            sequential_recipient = self.sequential_recipient_var.get()
            sequential_sender = self.sequential_sender_var.get()

            self.log(f"[DEBUG] smtp_hosts={smtp_hosts}, port={smtp_port}, chunk_size={chunk_size}, rate/min={rate_per_min}")
            self._send_sem = asyncio.Semaphore(MAX_CONCURRENCY)

            # SMTP 연결 재사용: 시도하여 사용 가능한 클라이언트만 모음
            smtp_clients = {}
            for host in smtp_hosts:
                try:
                    client = SMTP(
                        hostname=host,
                        port=smtp_port,
                        start_tls=True,
                        validate_certs=not getattr(self, "skip_cert_var", tk.BooleanVar(value=False)).get()
                    )
                    await client.connect()
                    if use_login and smtp_user and smtp_pass:
                        await client.login(smtp_user, smtp_pass)
                    smtp_clients[host] = client
                    self.log(f"[DEBUG] SMTP 연결 성공: {host}")
                except Exception as e:
                    self.log(f"❗ SMTP 연결 실패: {host} -> {e}")

            if not smtp_clients:
                self.log("❌ 사용 가능한 SMTP 연결이 없습니다. 확인 후 다시 시도하세요.")
                return
            
            if not smtp_hosts:
                self.log("⚠ SMTP 호스트가 없습니다.")
                return

            # 파일 제너레이터 준비
            for cycle in range(repeat_count):
                if self.stop_requested:
                    self.log("🛑 발송 중지")
                    return
                eml_iter = self.find_eml_files(root_dir)
                # peek first
                try:
                    first = next(eml_iter)
                except StopIteration:
                    first = None
                if first is None:
                    self.log("ℹ EML 루트에 .eml 파일이 없습니다.")
                    return
                eml_iter = itertools.chain([first], eml_iter)

                # total count 계산(선택적, 부담이 있으면 비활성화 가능)
                # self.total_count = sum(1 for _ in os.walk(root_dir) for f in _[2] if f.lower().endswith('.eml'))
                # 진행 인덱스
                global_index = 0

                while True:
                    if self.stop_requested:
                        self.log("🛑 발송 중지")
                        return

                    # chunk 구성
                    chunk = []
                    try:
                        for _ in range(chunk_size):
                            chunk.append(next(eml_iter))
                    except StopIteration:
                        pass

                    if not chunk:
                        break

                    # 각 chunk에서 eml별로 처리
                    for eml_path in chunk:
                        # pause handling
                        while self.pause_requested:
                            await asyncio.sleep(0.2)
                            if self.stop_requested:
                                self.log("🛑 발송 중지")
                                return

                        if self.stop_requested:
                            self.log("🛑 발송 중지")
                            return

                        # 최신 UI값 반영(수신자/발신자 동적 반영)
                        fixed_recipients = [r.strip() for r in self.recipient_entry.get().split(',') if r.strip()]
                        fixed_senders = [s.strip() for s in self.sender_entry.get().split(',') if s.strip()]
                        fixed_cc = self.cc_entry.get().strip()
                        fixed_bcc = self.bcc_entry.get().strip()

                        # Prepare sends according to modes
                        send_jobs = []  # list of tuples (recipient, sender)
                        if sequential_recipient and fixed_recipients:
                            recipient = fixed_recipients[global_index % len(fixed_recipients)]
                            if sequential_sender and fixed_senders:
                                sender = fixed_senders[global_index % len(fixed_senders)]
                                send_jobs.append((recipient, sender))
                            elif fixed_senders:
                                # sender batch with single recipient
                                for s in fixed_senders:
                                    send_jobs.append((recipient, s))
                            else:
                                send_jobs.append((recipient, None))
                        else:
                            # recipient batch
                            for recipient in fixed_recipients:
                                if sequential_sender and fixed_senders:
                                    sender = fixed_senders[global_index % len(fixed_senders)]
                                    send_jobs.append((recipient, sender))
                                elif fixed_senders:
                                    for s in fixed_senders:
                                        send_jobs.append((recipient, s))
                                else:
                                    send_jobs.append((recipient, None))

                        # For each send job, dispatch to all smtp_hosts concurrently (건바이건 연결)
                        tasks = []
                        for recipient, sender in send_jobs:
                            for host in smtp_hosts:
                                tasks.append(asyncio.create_task(self._send_with_sem(
                                    eml_path, host, smtp_user, smtp_pass, smtp_port, use_login, recipient, sender, fixed_cc, fixed_bcc, per_send_delay
                                )))

                        if tasks:
                            # gather and wait; return_exceptions True to continue on failures
                            results = await asyncio.gather(*tasks, return_exceptions=True)
                            # gather results processed within _send_with_sem; we simply continue

                        global_index += 1
                        # per-send pacing: per_send_delay already applied inside individual send, but add small throttle between files
                        await asyncio.sleep(CHUNK_DELAY)

            self.log("🏁 전체 발송 완료")
        return await inner()

    async def _send_with_sem(self, eml_path, smtp_host, smtp_user, smtp_pass, smtp_port, use_login, recipient, sender, cc, bcc, per_send_delay):
        async with self._send_sem:
            if self.stop_requested:
                return
            try:
                if per_send_delay > 0:
                    await asyncio.sleep(per_send_delay)

                with open(eml_path, 'r', encoding='utf-8', errors='replace') as f:
                    eml_text = f.read()

                if sender:
                    from_addr = sender
                else:
                    import email
                    msg = email.message_from_string(eml_text)
                    from_addr = msg.get('From') or smtp_user or ""

                patched = self.patch_headers(eml_text, from_addr, recipient, cc if cc else None)

                rcpt_list = [recipient]
                if cc:
                    rcpt_list += [c.strip() for c in cc.split(',') if c.strip()]
                if bcc:
                    rcpt_list += [b.strip() for b in bcc.split(',') if b.strip()]

                client = SMTP(
                    hostname=smtp_host,
                    port=smtp_port,
                    start_tls=True,
                    validate_certs=not getattr(self, "skip_cert_var", tk.BooleanVar(value=False)).get()
                )
                try:
                    await client.connect()
                    if use_login and smtp_user and smtp_pass:
                        await client.login(smtp_user, smtp_pass)
                    await client.sendmail(from_addr, rcpt_list, patched.encode('utf-8'))
                    self.success_count += 1
                    self.log(f"✅ {os.path.basename(eml_path)} → {recipient} (from={from_addr}) [{smtp_host}]")
                except Exception as e:
                    self.fail_count += 1
                    self.log(f"❌ 실패 {os.path.basename(eml_path)} → {recipient} [{smtp_host}] : {e}")
                    try:
                        with open(self.fail_log_path, "a", newline='', encoding="utf-8") as f:
                            writer = csv.writer(f)
                            writer.writerow([os.path.basename(eml_path), recipient, from_addr, str(e)])
                    except Exception:
                        pass
                finally:
                    try:
                        await client.quit()
                    except Exception:
                        try:
                            await client.close()
                        except Exception:
                            pass
                    self.update_status()
            except Exception as e:
                self.fail_count += 1
                self.log(f"❌ 내부 오류 {os.path.basename(eml_path)} → {recipient} : {e}")
                try:
                    with open(self.fail_log_path, "a", newline='', encoding="utf-8") as f:
                        writer = csv.writer(f)
                        writer.writerow([os.path.basename(eml_path), recipient, sender or "", str(e)])
                except Exception:
                    pass
                self.update_status()

if __name__ == "__main__":
    root = tk.Tk()
    app = EmailSenderGUI(root)
    root.mainloop()
