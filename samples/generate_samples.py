"""Generates the sample CVs (PDF/DOCX) and jobs.json used for testing the app.

All people, companies' contact details, emails and phone numbers are fictional.
Re-run after editing the data below:  pip install reportlab  &&  python samples/generate_samples.py
"""

import json
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

HERE = Path(__file__).resolve().parent
CV_DIR = HERE / "cvs"

JOBS = [
    {
        "key": "python_backend",
        "title": "Senior Python Backend Developer",
        "description": (
            "We are hiring a Senior Python Developer with 3+ years of FastAPI experience to build "
            "production APIs for our machine learning platform. You will design REST APIs, work with "
            "PostgreSQL and SQLAlchemy, containerise services with Docker, integrate ML models into "
            "production pipelines, write automated tests, and collaborate with data scientists to deploy "
            "reliable ML workflows. Experience with CI/CD and cloud deployment is a plus."
        ),
        "required_skills": ["Python", "FastAPI", "SQL", "PostgreSQL", "Docker", "ML pipelines", "REST APIs", "Testing"],
        "pass_threshold": 60,
        "language": "en",
    },
    {
        "key": "nlp_data_scientist",
        "title": "Data Scientist NLP (H/F)",
        "description": (
            "Nous recherchons un(e) Data Scientist spécialisé(e) en traitement automatique du langage "
            "(NLP) pour analyser des documents en français, anglais et arabe. Missions : entraîner et "
            "évaluer des modèles de classification et d'extraction d'information, utiliser des modèles "
            "transformers (BERT, CamemBERT, AraBERT), construire des pipelines de données en Python, "
            "présenter les résultats aux équipes métier. Profil : Master ou ingénieur en data science, "
            "2 ans d'expérience minimum, maîtrise de Python, scikit-learn, PyTorch et SQL."
        ),
        "required_skills": ["Python", "NLP", "Transformers", "PyTorch", "scikit-learn", "SQL", "Model evaluation"],
        "pass_threshold": 60,
        "language": "fr",
    },
    {
        "key": "frontend_react",
        "title": "Frontend Developer (React / TypeScript)",
        "description": (
            "Join our product team as a Frontend Developer. You will build responsive web interfaces "
            "with React and TypeScript, consume REST APIs, manage state, write unit and end-to-end tests, "
            "and work closely with designers to deliver accessible, fast user experiences. 2+ years of "
            "professional React experience required; Next.js and design-system experience are a plus."
        ),
        "required_skills": ["React", "TypeScript", "JavaScript", "CSS", "REST APIs", "Testing", "Accessibility"],
        "pass_threshold": 60,
        "language": "en",
    },
    {
        "key": "devops_cloud",
        "title": "DevOps / Cloud Engineer",
        "description": (
            "We need a DevOps Engineer to run and automate our cloud infrastructure. Responsibilities: "
            "manage Kubernetes clusters, write infrastructure as code with Terraform, build CI/CD "
            "pipelines (GitHub Actions or GitLab CI), monitor services with Prometheus and Grafana, "
            "and improve security and reliability on AWS. 3+ years of experience with Linux, Docker "
            "and at least one major cloud provider required."
        ),
        "required_skills": ["Kubernetes", "Docker", "Terraform", "AWS", "CI/CD", "Linux", "Monitoring"],
        "pass_threshold": 60,
        "language": "en",
    },
]

# Each CV: file name, format, intended fit per job (for the tester), and content.
CVS = [
    {
        "file": "01_Karim_Mansour_Senior_Python_Backend.pdf",
        "fit": {"python_backend": "strong", "devops_cloud": "partial"},
        "name": "Karim Mansour",
        "headline": "Senior Python Backend Engineer",
        "contact": "karim.mansour@example.com | +216 20 111 001 | Tunis, Tunisia",
        "summary": "Backend engineer with 6 years of experience building high-traffic Python APIs and putting machine learning models into production.",
        "experience": [
            ("Senior Backend Engineer, DataPulse Analytics", "Jan 2022 - Present", [
                "Designed and maintained 12 FastAPI microservices serving 3M requests per day.",
                "Built ML inference pipelines with MLflow and Celery; cut model deployment time from 2 days to 2 hours.",
                "Migrated PostgreSQL schemas with SQLAlchemy and Alembic; reduced slow queries by 60%.",
                "Containerised all services with Docker and deployed them on Kubernetes through GitLab CI.",
            ]),
            ("Python Developer, Medina Soft", "Sep 2019 - Dec 2021", [
                "Developed Django and Flask REST APIs for e-commerce clients.",
                "Introduced pytest with 85% coverage and code reviews for a team of 5.",
            ]),
        ],
        "education": ["Engineering Degree in Computer Science, ENSI, 2019"],
        "skills": "Python, FastAPI, Django, SQLAlchemy, PostgreSQL, Redis, Docker, Kubernetes, MLflow, Celery, pytest, GitLab CI, AWS",
        "languages": "Arabic (native), French (fluent), English (fluent)",
        "certifications": "AWS Certified Developer - Associate (2023)",
    },
    {
        "file": "02_Leila_Haddad_Python_Django_Developer.pdf",
        "fit": {"python_backend": "good"},
        "name": "Leila Haddad",
        "headline": "Python Developer",
        "contact": "leila.haddad@example.com | +216 22 111 002 | Sfax, Tunisia",
        "summary": "Python developer with 3 years of experience in Django REST APIs, recently moving to FastAPI for new services.",
        "experience": [
            ("Backend Developer, Sahel Fintech", "Mar 2023 - Present", [
                "Built payment and reporting APIs with Django REST Framework and MySQL.",
                "Wrote the team's first FastAPI service for notifications, with async endpoints.",
                "Set up Docker Compose for local development.",
            ]),
            ("Junior Developer, WebNova", "Jul 2021 - Feb 2023", [
                "Maintained Django back-office applications and wrote SQL reports.",
            ]),
        ],
        "education": ["Master in Software Engineering, FSEGS, 2021"],
        "skills": "Python, Django, Django REST Framework, FastAPI (basic), MySQL, SQL, Docker, Git, unit testing",
        "languages": "Arabic (native), French (fluent), English (good)",
        "certifications": "",
    },
    {
        "file": "03_Yassine_Gharbi_Developpeur_Python_Junior.pdf",
        "fit": {"python_backend": "partial"},
        "name": "Yassine Gharbi",
        "headline": "Développeur Python Junior",
        "contact": "yassine.gharbi@example.com | +216 23 111 003 | Sousse, Tunisie",
        "summary": "Jeune diplômé passionné par le développement backend, avec un stage de 6 mois en Python et Flask.",
        "experience": [
            ("Stagiaire Développeur Backend, Atlas Digital", "Févr. 2025 - Juil. 2025", [
                "Développement d'une API Flask pour la gestion des réservations.",
                "Écriture de requêtes SQL sur SQLite et PostgreSQL.",
                "Découverte de Docker pour le déploiement de l'API.",
            ]),
        ],
        "education": ["Licence en Informatique de Gestion, ISIG Kairouan, 2025"],
        "skills": "Python, Flask, SQL, SQLite, HTML, CSS, Git, notions de Docker",
        "languages": "Arabe (maternelle), Français (courant), Anglais (intermédiaire)",
        "certifications": "",
    },
    {
        "file": "04_Nour_Ben_Ali_Data_Analyst_to_Developer.docx",
        "fit": {"python_backend": "weak", "nlp_data_scientist": "weak"},
        "name": "Nour Ben Ali",
        "headline": "Data Analyst learning software development",
        "contact": "nour.benali@example.com | +216 24 111 004 | Ariana, Tunisia",
        "summary": "Data analyst with 4 years in Excel, Power BI and SQL reporting, currently learning Python through online courses.",
        "experience": [
            ("Data Analyst, Carthage Retail", "Jan 2022 - Present", [
                "Built Power BI dashboards for sales and stock management.",
                "Wrote SQL queries for monthly reporting.",
                "Automated two Excel reports with small Python scripts (pandas).",
            ]),
            ("Reporting Assistant, Olive Insurance", "Sep 2020 - Dec 2021", [
                "Prepared weekly Excel reports for management.",
            ]),
        ],
        "education": ["Bachelor in Business Intelligence, IHEC Carthage, 2020"],
        "skills": "SQL, Excel, Power BI, pandas (beginner), Python (beginner)",
        "languages": "Arabic (native), French (fluent), English (good)",
        "certifications": "Microsoft PL-300 Power BI Data Analyst",
    },
    {
        "file": "05_Amira_Trabelsi_Ingenieure_NLP.pdf",
        "fit": {"nlp_data_scientist": "strong", "python_backend": "partial"},
        "name": "Amira Trabelsi",
        "headline": "Ingénieure NLP / Data Scientist",
        "contact": "amira.trabelsi@example.com | +216 25 111 005 | Tunis, Tunisie",
        "summary": "Docteure en informatique, 4 ans d'expérience en NLP multilingue (français, anglais, arabe) et mise en production de modèles transformers.",
        "experience": [
            ("Data Scientist NLP, LinguaTech", "Oct 2022 - Aujourd'hui", [
                "Fine-tuning de CamemBERT et AraBERT pour la classification de 2 millions de documents (F1 = 0,91).",
                "Extraction d'entités nommées sur des contrats en arabe et en français.",
                "Mise en place de pipelines d'évaluation et de suivi des modèles avec MLflow.",
                "Présentation mensuelle des résultats aux équipes métier.",
            ]),
            ("Doctorante, Laboratoire RIADI", "Sept. 2019 - Sept. 2022", [
                "Thèse sur l'analyse de sentiments en dialecte tunisien ; 3 publications en conférence.",
            ]),
        ],
        "education": ["Doctorat en Informatique (NLP), ENSI, 2022", "Diplôme d'ingénieur en informatique, ENSI, 2019"],
        "skills": "Python, PyTorch, Hugging Face Transformers, scikit-learn, spaCy, SQL, MLflow, FastAPI, Docker",
        "languages": "Arabe (maternelle), Français (bilingue), Anglais (courant)",
        "certifications": "DeepLearning.AI NLP Specialization",
    },
    {
        "file": "06_Mehdi_Jaziri_Data_Scientist.pdf",
        "fit": {"nlp_data_scientist": "good"},
        "name": "Mehdi Jaziri",
        "headline": "Data Scientist",
        "contact": "mehdi.jaziri@example.com | +216 26 111 006 | Monastir, Tunisia",
        "summary": "Data scientist with 3 years of experience in predictive modelling and one production text classification project.",
        "experience": [
            ("Data Scientist, TeleNord", "Feb 2023 - Present", [
                "Built churn prediction models with scikit-learn and XGBoost (AUC 0.87).",
                "Classified customer complaints with TF-IDF and a fine-tuned DistilBERT model.",
                "Wrote SQL pipelines in BigQuery for feature engineering.",
            ]),
            ("Junior Data Scientist, Insight Lab", "Jun 2022 - Jan 2023", [
                "Cleaned data and built dashboards for A/B test analysis.",
            ]),
        ],
        "education": ["Master in Data Science, ISAMM, 2022"],
        "skills": "Python, scikit-learn, XGBoost, pandas, SQL, BigQuery, TF-IDF, DistilBERT, matplotlib",
        "languages": "Arabic (native), French (fluent), English (fluent)",
        "certifications": "Google Professional Data Engineer (in progress)",
    },
    {
        "file": "07_Salma_Bouazizi_Arabic_ML_Student.docx",
        "fit": {"nlp_data_scientist": "partial"},
        "language": "ar",
        "name": "سلمى بوعزيزي",
        "headline": "طالبة ماجستير في تعلم الآلة",
        "contact": "salma.bouazizi@example.com | +216 27 111 007 | صفاقس، تونس",
        "summary": "طالبة ماجستير في علم البيانات مهتمة بمعالجة اللغة العربية الطبيعية، أنجزت عدة مشاريع أكاديمية في تصنيف النصوص.",
        "experience": [
            ("متدربة في علم البيانات، شركة نوما للحلول الرقمية", "جوان 2025 - سبتمبر 2025", [
                "تدريب نموذج AraBERT لتصنيف تعليقات العملاء باللغة العربية.",
                "تنظيف البيانات وتحليلها باستعمال Python و pandas.",
                "كتابة استعلامات SQL لاستخراج البيانات.",
            ]),
        ],
        "education": ["ماجستير بحث في علم البيانات، جامعة صفاقس، 2026 (قيد الإنجاز)", "إجازة في الإعلامية، 2024"],
        "skills": "Python, pandas, scikit-learn, PyTorch (مبتدئة), AraBERT, SQL",
        "languages": "العربية (اللغة الأم)، الفرنسية (جيد)، الإنجليزية (جيد)",
        "certifications": "",
    },
    {
        "file": "08_Omar_Chaabane_AI_Research_Intern.docx",
        "fit": {"nlp_data_scientist": "partial", "python_backend": "partial"},
        "name": "Omar Chaabane",
        "headline": "AI Engineering Student - Research Internship Profile",
        "contact": "omar.chaabane@example.com | +216 28 111 008 | Tunis, Tunisia",
        "summary": "Final-year AI engineering student with research experience in retrieval-augmented generation and LLM evaluation.",
        "experience": [
            ("Research Intern, University NLP Lab", "Feb 2026 - Jun 2026", [
                "Built a retrieval-augmented question answering prototype with LangChain and FAISS.",
                "Evaluated 4 open LLMs on a French legal QA benchmark.",
                "Exposed the prototype through a small FastAPI service.",
            ]),
        ],
        "education": ["Engineering Degree in AI and Data Science (final year), ESPRIT, 2026"],
        "skills": "Python, PyTorch, LangChain, FAISS, Hugging Face, FastAPI, Git, LaTeX",
        "languages": "Arabic (native), French (fluent), English (fluent), German (basic)",
        "certifications": "",
    },
    {
        "file": "09_Ines_Kallel_Senior_React_Developer.pdf",
        "fit": {"frontend_react": "strong"},
        "name": "Ines Kallel",
        "headline": "Senior Frontend Developer",
        "contact": "ines.kallel@example.com | +216 29 111 009 | Tunis, Tunisia",
        "summary": "Frontend developer with 5 years of React and TypeScript, focused on accessible design systems and performance.",
        "experience": [
            ("Senior Frontend Developer, ShopLine", "Apr 2022 - Present", [
                "Led the migration of a 200-screen app from JavaScript to TypeScript and React 18.",
                "Built a shared design system with Storybook used by 4 product teams.",
                "Raised Lighthouse accessibility score from 68 to 97.",
                "Wrote unit tests with Jest and React Testing Library and E2E tests with Playwright.",
            ]),
            ("Frontend Developer, Agence Pixel", "Sep 2020 - Mar 2022", [
                "Built client websites with React, Next.js and REST APIs.",
            ]),
        ],
        "education": ["Master in Web Development, ISET Rades, 2020"],
        "skills": "React, TypeScript, JavaScript, Next.js, Redux Toolkit, CSS, Tailwind, Storybook, Jest, Playwright, REST APIs, accessibility (WCAG)",
        "languages": "Arabic (native), French (fluent), English (fluent)",
        "certifications": "",
    },
    {
        "file": "10_Hatem_Riahi_Developpeur_Front_Vue.pdf",
        "fit": {"frontend_react": "good"},
        "name": "Hatem Riahi",
        "headline": "Développeur Front-end",
        "contact": "hatem.riahi@example.com | +216 50 111 010 | Nabeul, Tunisie",
        "summary": "Développeur front-end avec 3 ans d'expérience en Vue.js, en transition vers React depuis un an.",
        "experience": [
            ("Développeur Front-end, Medicare Apps", "Janv. 2023 - Aujourd'hui", [
                "Développement d'interfaces Vue 3 pour une application de prise de rendez-vous.",
                "Réécriture du module de facturation en React et TypeScript.",
                "Intégration d'API REST et tests unitaires avec Vitest.",
            ]),
            ("Intégrateur Web, Studio Bleu", "Juin 2022 - Déc. 2022", [
                "Intégration de maquettes Figma en HTML, CSS et JavaScript.",
            ]),
        ],
        "education": ["Licence en Technologies de l'Information, ISET Nabeul, 2022"],
        "skills": "JavaScript, TypeScript, Vue.js, React, CSS, Sass, REST APIs, Vitest, Figma",
        "languages": "Arabe (maternelle), Français (courant), Anglais (intermédiaire)",
        "certifications": "",
    },
    {
        "file": "11_Rania_Mejri_Graphic_Designer.pdf",
        "fit": {"frontend_react": "weak"},
        "name": "Rania Mejri",
        "headline": "Graphic and Web Designer",
        "contact": "rania.mejri@example.com | +216 51 111 011 | Bizerte, Tunisia",
        "summary": "Creative designer with 4 years in branding and UI mock-ups, with basic HTML and CSS skills.",
        "experience": [
            ("Graphic Designer, Bright Media", "Mar 2022 - Present", [
                "Designed brand identities and social media visuals for 30 clients.",
                "Created website mock-ups in Figma and Adobe XD.",
                "Built two simple landing pages in HTML and CSS.",
            ]),
        ],
        "education": ["Bachelor in Graphic Design, ISBAT, 2021"],
        "skills": "Figma, Adobe Photoshop, Illustrator, Adobe XD, HTML, CSS",
        "languages": "Arabic (native), French (fluent), English (good)",
        "certifications": "",
    },
    {
        "file": "12_Sami_Ferchichi_DevOps_Engineer.pdf",
        "fit": {"devops_cloud": "strong", "python_backend": "partial"},
        "name": "Sami Ferchichi",
        "headline": "Senior DevOps Engineer",
        "contact": "sami.ferchichi@example.com | +216 52 111 012 | Tunis, Tunisia",
        "summary": "DevOps engineer with 7 years automating cloud infrastructure on AWS with Kubernetes and Terraform.",
        "experience": [
            ("Senior DevOps Engineer, CloudMed", "Jan 2021 - Present", [
                "Managed 6 production EKS Kubernetes clusters with Helm and Argo CD.",
                "Wrote all infrastructure as code in Terraform (VPC, RDS, IAM, EKS).",
                "Built GitHub Actions CI/CD pipelines; deployments went from weekly to 20 per day.",
                "Set up Prometheus, Grafana and alerting; cut incident detection time by 70%.",
            ]),
            ("System Administrator, NetServe", "Jun 2018 - Dec 2020", [
                "Administered Linux servers, Docker hosts and Nginx reverse proxies.",
            ]),
        ],
        "education": ["Engineering Degree in Networks and Telecommunications, SUP'COM, 2018"],
        "skills": "AWS, Kubernetes, EKS, Helm, Argo CD, Terraform, Docker, Linux, Bash, Python, GitHub Actions, Prometheus, Grafana",
        "languages": "Arabic (native), French (fluent), English (fluent)",
        "certifications": "Certified Kubernetes Administrator (CKA); AWS Solutions Architect - Associate",
    },
    {
        "file": "13_Walid_Saidi_Administrateur_Systemes.docx",
        "fit": {"devops_cloud": "good"},
        "name": "Walid Saidi",
        "headline": "Administrateur Systèmes et Réseaux",
        "contact": "walid.saidi@example.com | +216 53 111 013 | Gabès, Tunisie",
        "summary": "Administrateur systèmes Linux avec 5 ans d'expérience, en montée en compétences sur Docker, le cloud et l'automatisation.",
        "experience": [
            ("Administrateur Systèmes, Groupe Chimique Sud", "Mars 2021 - Aujourd'hui", [
                "Administration de 80 serveurs Linux (Ubuntu, CentOS) et sauvegardes.",
                "Automatisation des déploiements avec Ansible et scripts Bash.",
                "Conteneurisation de deux applications internes avec Docker.",
                "Supervision avec Zabbix puis migration vers Prometheus.",
            ]),
            ("Technicien Réseau, TunNet", "Sept. 2019 - Févr. 2021", [
                "Configuration de routeurs et pare-feu.",
            ]),
        ],
        "education": ["Licence Appliquée en Réseaux Informatiques, ISET Gabès, 2019"],
        "skills": "Linux, Bash, Ansible, Docker, Prometheus, Zabbix, Nginx, notions d'AWS et de GitLab CI",
        "languages": "Arabe (maternelle), Français (courant), Anglais (intermédiaire)",
        "certifications": "RHCSA - Red Hat Certified System Administrator",
    },
    {
        "file": "14_Hela_Dridi_Backend_Developer_Java.pdf",
        "fit": {"devops_cloud": "partial", "python_backend": "partial"},
        "name": "Hela Dridi",
        "headline": "Backend Developer (Java)",
        "contact": "hela.dridi@example.com | +216 54 111 014 | Tunis, Tunisia",
        "summary": "Java backend developer with 4 years of Spring Boot experience and hands-on Docker and CI/CD work.",
        "experience": [
            ("Backend Developer, BankSoft", "Jan 2022 - Present", [
                "Developed Spring Boot microservices with PostgreSQL.",
                "Wrote Dockerfiles and Jenkins pipelines for 8 services.",
                "Wrote a few Python scripts for data migration.",
            ]),
            ("Java Developer, Infotech", "Sep 2020 - Dec 2021", [
                "Maintained Java EE applications.",
            ]),
        ],
        "education": ["Engineering Degree in Software Engineering, INSAT, 2020"],
        "skills": "Java, Spring Boot, PostgreSQL, SQL, Docker, Jenkins, Git, REST APIs, Python (basic)",
        "languages": "Arabic (native), French (fluent), English (good)",
        "certifications": "Oracle Certified Professional Java SE 11",
    },
    {
        "file": "15_Fatma_Khelifi_Comptable.pdf",
        "fit": {},
        "name": "Fatma Khelifi",
        "headline": "Comptable",
        "contact": "fatma.khelifi@example.com | +216 55 111 015 | Kairouan, Tunisie",
        "summary": "Comptable avec 6 ans d'expérience en comptabilité générale, déclarations fiscales et paie.",
        "experience": [
            ("Comptable, Cabinet Ben Salem", "Janv. 2020 - Aujourd'hui", [
                "Tenue de la comptabilité de 40 PME.",
                "Préparation des déclarations fiscales et sociales.",
                "Gestion de la paie avec Sage.",
            ]),
        ],
        "education": ["Licence en Comptabilité, ISCAE, 2019"],
        "skills": "Comptabilité générale, fiscalité, Sage, Excel",
        "languages": "Arabe (maternelle), Français (courant)",
        "certifications": "",
    },
    {
        "file": "16_Adam_Zouari_Sales_Marketing_Manager.docx",
        "fit": {},
        "name": "Adam Zouari",
        "headline": "Sales and Marketing Manager",
        "contact": "adam.zouari@example.com | +216 56 111 016 | Sousse, Tunisia",
        "summary": "Sales manager with 8 years in B2B sales and digital marketing campaigns.",
        "experience": [
            ("Sales Manager, MedEquip Tunisia", "Feb 2020 - Present", [
                "Managed a team of 6 sales representatives; grew revenue by 35% in two years.",
                "Ran LinkedIn and Google Ads campaigns.",
            ]),
            ("Sales Representative, AutoParts Plus", "Jan 2017 - Jan 2020", [
                "Handled 120 B2B client accounts.",
            ]),
        ],
        "education": ["Master in Marketing, IHEC Sousse, 2016"],
        "skills": "B2B sales, negotiation, CRM (HubSpot), Google Ads, LinkedIn marketing, Excel",
        "languages": "Arabic (native), French (fluent), English (fluent), Italian (good)",
        "certifications": "HubSpot Inbound Marketing",
    },
]

LABELS = {
    "en": ("Profile", "Experience", "Education", "Skills", "Languages", "Certifications"),
    "fr": ("Profil", "Expérience professionnelle", "Formation", "Compétences", "Langues", "Certifications"),
    "ar": ("الملف الشخصي", "الخبرة المهنية", "التكوين", "المهارات", "اللغات", "الشهادات"),
}


def cv_language(cv: dict) -> str:
    if cv.get("language"):
        return cv["language"]
    return "fr" if any(ch in cv["summary"] for ch in "éèàçù") or " de " in cv["summary"] else "en"


def write_pdf(cv: dict, path: Path) -> None:
    labels = LABELS[cv_language(cv)]
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Title"], alignment=0, fontSize=18, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=3, textColor="#1e3a8a")
    body = ParagraphStyle("body", parent=styles["BodyText"], fontSize=10, leading=13)
    story = [
        Paragraph(cv["name"], h1),
        Paragraph(f"<b>{cv['headline']}</b>", body),
        Paragraph(cv["contact"], body),
        Paragraph(labels[0], h2),
        Paragraph(cv["summary"], body),
        Paragraph(labels[1], h2),
    ]
    for role, dates, bullets in cv["experience"]:
        story.append(Paragraph(f"<b>{role}</b> ({dates})", body))
        for bullet in bullets:
            story.append(Paragraph(f"- {bullet}", body))
        story.append(Spacer(1, 4))
    story.append(Paragraph(labels[2], h2))
    story += [Paragraph(item, body) for item in cv["education"]]
    story += [Paragraph(f"{labels[3]}:", h2), Paragraph(cv["skills"], body)]
    story += [Paragraph(f"{labels[4]}:", h2), Paragraph(cv["languages"], body)]
    if cv["certifications"]:
        story += [Paragraph(f"{labels[5]}:", h2), Paragraph(cv["certifications"], body)]
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.5 * cm,
                      title=f"CV - {cv['name']}").build(story)


def write_docx(cv: dict, path: Path) -> None:
    language = cv_language(cv)
    labels = LABELS[language]
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    rtl = language == "ar"

    def para(text: str, bold: bool = False, size: float | None = None, style: str | None = None):
        p = doc.add_paragraph(style=style)
        run = p.add_run(text)
        run.bold = bold
        if size:
            run.font.size = Pt(size)
        if rtl:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            run.font.rtl = True
        return p

    para(cv["name"], bold=True, size=18)
    para(cv["headline"], bold=True)
    para(cv["contact"])
    para(labels[0], bold=True, size=12)
    para(cv["summary"])
    para(labels[1], bold=True, size=12)
    for role, dates, bullets in cv["experience"]:
        para(f"{role} ({dates})", bold=True)
        for bullet in bullets:
            para(f"- {bullet}")
    para(labels[2], bold=True, size=12)
    for item in cv["education"]:
        para(item)
    para(f"{labels[3]}:", bold=True, size=12)
    para(cv["skills"])
    para(f"{labels[4]}:", bold=True, size=12)
    para(cv["languages"])
    if cv["certifications"]:
        para(f"{labels[5]}:", bold=True, size=12)
        para(cv["certifications"])
    doc.core_properties.title = f"CV - {cv['name']}"
    doc.save(path)


def main() -> None:
    CV_DIR.mkdir(parents=True, exist_ok=True)
    for cv in CVS:
        path = CV_DIR / cv["file"]
        (write_pdf if path.suffix == ".pdf" else write_docx)(cv, path)
    jobs = [
        {
            **{k: v for k, v in job.items()},
            "expected": {
                level: [cv["file"] for cv in CVS if cv["fit"].get(job["key"]) == level]
                for level in ("strong", "good", "partial", "weak")
            },
        }
        for job in JOBS
    ]
    (HERE / "jobs.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(CVS)} CVs to {CV_DIR} and {len(jobs)} jobs to jobs.json")


if __name__ == "__main__":
    main()
