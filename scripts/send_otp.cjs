const nodemailer = require('nodemailer');

async function main() {
    if (!process.env.SMTP_USER || !process.env.SMTP_PASSWORD) throw new Error('Missing SMTP settings');
    const transporter = nodemailer.createTransport({
        service: 'gmail',
        auth: { user: process.env.SMTP_USER, pass: process.env.SMTP_PASSWORD },
        connectionTimeout: 10000, greetingTimeout: 10000, socketTimeout: 15000,
        disableFileAccess: true, disableUrlAccess: true
    });
    try {
        if (process.argv.includes('--verify')) {
            await transporter.verify();
            process.stdout.write('SMTP connection and authentication verified.\n');
            return;
        }
        let input = '';
        for await (const chunk of process.stdin) {
            input += chunk;
            if (input.length > 4096) throw new Error('Invalid mail request');
        }
        const { email, code } = JSON.parse(input);
        if (typeof email !== 'string' || !/^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(email)
            || typeof code !== 'string' || !/^\d{6}$/.test(code)) throw new Error('Invalid mail request');
        const result = await transporter.sendMail({
            from: { name: process.env.MAIL_FROM_NAME || 'MP BURST', address: process.env.SMTP_USER },
            to: { address: email },
            subject: 'MP BURST — Login verification code',
            text: `Your MP BURST login code is ${code}.\n\nThis code expires in 5 minutes and can be used once. Do not share it.\nIf you did not request this login, you can ignore this email.`,
            html: `<div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;padding:24px"><h1>MP BURST</h1><h2>Verify your login</h2><p>Enter this code to finish signing in:</p><p style="font-size:32px;letter-spacing:6px;font-weight:bold">${code}</p><p>Expires in <strong>5 minutes</strong>. Use it once and do not share it.</p><p>If you did not request this login, you can ignore this email.</p></div>`
        });
        if (!result.accepted || !result.accepted.length) throw new Error('Recipient not accepted');
    } finally {
        transporter.close();
    }
}

main().catch(error => {
    // Never print provider messages, recipient addresses, codes, or credentials.
    process.stderr.write(`Mail delivery failed (${error.code || 'MAIL_ERROR'}).\n`);
    process.exitCode = 1;
});
