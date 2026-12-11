"""Topic, industry and CTA suggestions from captions, using each company's own topics (its market profile)."""

from django.test import TestCase

from apps.brand.services import topics
from apps.workspace.services import market, settings_store
from core.models import Company


class TopicTests(TestCase):
    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.addCleanup(market.use_company, None)

    def test_avaibe_keeps_the_topics_it_had(self):
        # Migration 0042 moved AVAIBE's topics from the code into its profile, unchanged
        market.use_company(Company.objects.get(slug="avaibe").id)
        self.assertEqual(topics.suggest_topic("Is your school struggling to manage daily tasks? AVAIBE’s LMS helps"), "Education & LMS")
        self.assertEqual(topics.suggest_topic("THE AI CODING SHOWDOWN IS ON. Muse Code 🆚 Claude Code"), "AVAIBE Tech Debate")
        self.assertEqual(topics.suggest_topic("What if your ERP could bring every part of your business together?"), "ERP & CRM")
        # #UAE in the hashtags alone must not make a post "UAE"
        self.assertNotEqual(topics.suggest_topic("A new image model is out. #UAE #Dubai"), "UAE AI & innovation")
        self.assertEqual(topics.hashtags("Hello #Uae #DigitalMarketing"), ["#Uae", "#DigitalMarketing"])
        self.assertEqual(topics.suggest("Follow AVAIBE for more")["cta"], "Follow us")

    def test_each_company_uses_its_own_topics(self):
        co = Company.objects.create(name="Gulf Clinics", slug="gulf-clinics", country="SA")
        market.use_company(co.id)
        self.assertIsNone(topics.suggest_topic("Our new cardiology wing opens today"))  # no topics yet: no guess

        settings_store.save(
            "market",
            {
                "topics": [
                    {"name": "Patient stories", "keywords": ["patient", "recovery"], "rule": "opening"},
                    {"name": "Cardiology", "keywords": ["cardio", r"\bheart\b"], "industry": "Healthcare"},
                    {"name": "Dental", "keywords": ["dental", "teeth"]},
                    {"name": "Pharmacy", "keywords": ["pharmacy", "prescription"]},
                    {"name": "Our services", "keywords": ["we offer"], "covers": ["Cardiology", "Dental", "Pharmacy"]},
                    {"name": "Health news", "keywords": ["health"], "rule": "fallback"},
                ]
            },
            co.id,
        )
        market.use_company(co.id)
        self.assertEqual(topics.suggest("Our new cardiology wing opens today"), {"topic": "Cardiology", "industry": "Healthcare", "cta": None})
        self.assertEqual(topics.suggest_topic("A patient's recovery after heart surgery"), "Patient stories")  # opening line wins
        self.assertEqual(topics.suggest_topic("Cardiology, dental care and a 24h pharmacy under one roof"), "Our services")
        self.assertEqual(topics.suggest_topic("Five health habits for winter"), "Health news")  # nothing else matched
        self.assertEqual(topics.suggest("Follow Gulf Clinics for more tips")["cta"], "Follow us")

    def test_topic_keywords_are_checked(self):
        co = Company.objects.create(name="Plain Co", slug="plain-co")
        for bad, words in [
            ({"topics": [{"name": "Broken", "keywords": ["(unclosed"]}]}, "not valid"),
            ({"topics": [{"name": "Empty", "keywords": [" "]}]}, "at least one keyword"),
            ({"topics": [{"name": "Same", "keywords": ["a"]}, {"name": "same", "keywords": ["b"]}]}, "different name"),
        ]:
            with self.assertRaises(Exception) as e:
                settings_store.save("market", bad, co.id)
            self.assertIn(words, str(e.exception))
