"""Read-only provider checks. No emails are sent; no credentials are printed."""
import os
import smtplib
from dotenv import load_dotenv


def main():
    load_dotenv()
    failed = False
    from app.mongo import database
    from app.services.otp import mail_environment
    checks = [('MongoDB', lambda: database().command('ping'))]
    def smtp():
        env = mail_environment()
        with smtplib.SMTP_SSL(env.get('SMTP_HOST', 'smtp.gmail.com'), int(env.get('SMTP_PORT', '465')), timeout=20) as server:
            server.login(env['SMTP_USER'], env['SMTP_PASSWORD'])
    checks.append(('SMTP authentication (no email sent)', smtp))
    def groq_check():
        import groq
        with groq.Groq(api_key=os.environ['GROQ_API_KEY'], timeout=20, max_retries=0) as client:
            reply = client.chat.completions.create(model=os.getenv('GROQ_MODEL', 'openai/gpt-oss-20b'),
                messages=[{'role': 'user', 'content': 'Reply with OK.'}], max_completion_tokens=128)
            if not reply.choices[0].message.content:
                raise RuntimeError('No reply')
    if os.getenv('GROQ_API_KEY'):
        checks.append(('Groq response', groq_check))
    for name, check in checks:
        try:
            check()
            print(f'{name}: PASS')
        except Exception as exc:
            failed = True
            status = getattr(exc, 'status_code', None)
            print(f'{name}: FAILED ({type(exc).__name__}, status={status})')
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
