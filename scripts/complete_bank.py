"""Fill bilingual fields from numbered scans and apply reviewed corrections."""
from import_keys import DATA, read, SessionLocal, Question, export, re
from app.services.exam import grade
from app.models import TestSession

notes = {
    (2026,1):("Parvati joins the Chambal, Belan joins the Tons, Tawa joins the Narmada and Gambhir joins the Kshipra.",
              "पार्वती चंबल में, बेलन टोंस में, तवा नर्मदा में और गंभीर क्षिप्रा में मिलती है।"),
    (2026,8):("Samrat Ashok Sagar is on the Halali, Bansagar on the Son, Harsi on the Parvati and Omkareshwar on the Narmada.",
              "सम्राट अशोक सागर हलाली पर, बाणसागर सोन पर, हरसी पार्वती पर और ओंकारेश्वर नर्मदा पर है।"),
    (2026,53):("The published pairing is Baiga–Narotia, Bharia–Bhumiya, Kol–Rohia and Sahariya–Dandami, in that order.",
               "प्रकाशित कुंजी में क्रम है बैगा–नरोटिया, भारिया–भूमिया, कोल–रोहिया और सहरिया–दंडामी।"),
    (2026,58):("Keshav Das wrote Kavipriya, Mishra wrote Gandhi Panchsati, Padmakar wrote Gangalahari and Ramuji wrote Gulabi Urdu.",
               "केशवदास की कृति कविप्रिया, मिश्र की गांधी पंचशती, पद्माकर की गंगालहरी और रमूजी की गुलाबी उर्दू है।"),
    (2026,59):("Nimadi is associated with Barwani and Khandwa, Korku with Betul and Narmadapuram, Bhili with Ratlam and Alirajpur, and Gondi with Mandla and Dindori.",
               "निमाड़ी बड़वानी और खंडवा से, कोरकू बैतूल और नर्मदापुरम से, भीली रतलाम और अलीराजपुर से तथा गोंडी मंडला और डिंडोरी से जुड़ी है।"),
    (2026,60):("Railo is associated with young people, Singaji and Daluji with Nirgun philosophy, Bambuliya with devotion and Alha-Udal with heroic tales.",
               "रैलो युवाओं का गीत है। सिंगाजी और डालुजी निर्गुण दर्शन से, बंबुलिया भक्ति से और आल्हा-ऊदल वीर गाथाओं से जुड़ा है।"),
    (2023,5):("The final key accepts both B and D. These programmes target fluorosis and oral health respectively, while A and C target specific nutrient deficiencies.",
              "अंतिम कुंजी में B और D दोनों मान्य हैं। ये क्रमशः फ्लोरोसिस और मुख स्वास्थ्य पर केंद्रित हैं, जबकि A और C पोषक तत्वों की कमी से संबंधित हैं।"),
    (2023,9):("The final key accepts A and C. Osteoclasts resorb bone during remodelling and fracture repair. Osteoblasts directly form new bone.",
              "अंतिम कुंजी में A और C मान्य हैं। ऑस्टियोक्लास्ट हड्डी के पुनर्गठन और फ्रैक्चर की मरम्मत में पुरानी अस्थि हटाते हैं। नई अस्थि सीधे ऑस्टियोब्लास्ट बनाते हैं।")
}

with SessionLocal() as db:
    for q in db.query(Question):
        if not q.source_urls:
            continue
        match = re.search(r'Set [A-D] · Q(\d+)', q.source_urls[0]['title'])
        if not match:
            continue
        n=int(match[1])
        path=DATA/'extraction'/f'{q.year}-{q.paper.value}'/f'{n}.json'
        if path.exists() and not q.question_hi:
            src=read(path)
            for lang in ('en','hi'):
                text=src['question_'+lang].split('\n[A]')[0].strip()
                opts=[re.sub(r'^\[[A-D]\]\s*','',s) for s in src['options_'+lang]]
                if lang=='hi' or q.year==2026:
                    setattr(q,'question_'+lang,text)
                    setattr(q,'options_'+lang,opts)
        if q.year==2026 and n in (53,59):
            opts=list(q.options_en)
            opts[0]='(i), (ii), (iii), (iv)' if n==53 else '(iii), (iv), (ii), (i)'
            q.options_en=q.options_hi=opts
        if q.year==2026 and n==1:
            q.question_hi=q.question_hi.replace('सूची-I को सूची-I से','सूची-I को सूची-II से')
        if q.year==2026 and n==60:
            q.question_hi=q.question_hi.replace('(c)ंबुलिया','(c) बंबुलिया')
        if q.paper.value=='GS1' and (q.year,n) in notes:
            q.explanation_en,q.explanation_hi=notes[q.year,n]
        if q.question_en.strip().upper()=='DELETED':
            q.answer=None
            q.verified=False
            q.explanation_en='Question omitted in the printed paper.'
            q.explanation_hi='मुद्रित प्रश्नपत्र में यह प्रश्न हटा दिया गया है।'
    db.flush()
    for session in db.query(TestSession).filter(TestSession.end_time.isnot(None)):
        grade(db,session)
    db.commit()
    export(db)
