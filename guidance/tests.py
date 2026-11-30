import base64
import json
import os
import time
from unittest import mock
from urllib.error import HTTPError

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from . import knowledge
from .models import AIPrompt, CallSession, Enquiry, Suppression

LLM = {"name": "Main", "url": "https://example.test/v1/chat/completions", "model": "test-model", "key": "test-key"}
BACKUP = {**LLM, "name": "Backup", "model": "backup-model"}


def reply(text, **fields):
    return {"reply": text, "language": fields.pop("language", "en-IN"), "consent": None, "profile": {},
            "recommended_course_id": None, "unanswered_question": None, "callback_requested": False,
            "callback_preference": None, "end_call": False, **fields}


@override_settings(GUIDANCE_LLMS=[LLM])
class CallFlowTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="counsellor", password="safe-test-password")
        self.client.force_login(user)
        AIPrompt.objects.create(owner=user, name="Test prompt", instructions="Use the supplied context.", active=True)
        response = self.client.post("/api/enquiries", {"name": "Kavya", "contact": "9000000042", "interest": "PLC",
                                                       "opted_in": True}, content_type="application/json")
        self.lead = response.json()["id"]

    def start(self, *replies):
        with mock.patch("guidance.ai.call_model", side_effect=list(replies)) as model:
            response = self.client.post(f"/api/enquiries/{self.lead}/sessions", {"language": "auto"},
                                        content_type="application/json")
        self.last_prompt = model.call_args.args[0] if model.call_args else None
        self.last_model = model.call_args.args[1] if model.call_args else None
        return response.json()

    def say(self, session, text, *replies, action="message"):
        with mock.patch("guidance.ai.call_model", side_effect=list(replies)) as model:
            response = self.client.post(f"/api/sessions/{session['id']}/turns",
                                        {"action": action, "text": text, "revision": session["revision"]},
                                        content_type="application/json")
        self.last_prompt = model.call_args.args[0] if model.call_args else None
        self.last_model = model.call_args.args[1] if model.call_args else None
        return response

    def test_full_call_is_ai_generated_and_saves_recommendation(self):
        session = self.start(reply("Hello, I'm an AI assistant. May I continue?"))
        self.assertEqual(session["messages"][0]["source"], "model")
        session = self.say(session, "vanakkam", reply("வணக்கம்! தொடரலாமா?", language="ta-IN", consent="given")).json()
        self.assertEqual((session["language"], session["state"]), ("ta-IN", "discovery"))
        session = self.say(session, "நான் MCA படித்தேன்", reply("MCA, நல்லது. PLC அனுபவம் உள்ளதா?", language="ta-IN",
                                                               profile={"qualification": "MCA"})).json()
        self.assertEqual(session["profile"], {"qualification": "MCA"})
        session = self.say(session, "இல்லை, PLC கற்க வேண்டும்", reply(
            "PLC Foundations உங்களுக்குப் பொருந்தும். கட்டணம் ₹12,000.", language="ta-IN",
            recommended_course_id="DEMO-PLC-01")).json()
        self.assertEqual((session["state"], session["course_id"]), ("followup", "DEMO-PLC-01"))
        self.assertTrue(all(m["source"] == "model" for m in session["messages"] if m["role"] == "assistant"))

    def test_prompt_contains_catalogue_and_conversation(self):
        session = self.start(reply("Hello, may I continue?"))
        self.say(session, "yes", reply("Great. What did you study?", consent="given"))
        system = self.last_prompt[0]["content"]
        self.assertIn("PLC Foundations", system)
        self.assertIn("Fee: Rs 12,000", system)
        self.assertIn('"reply"', system)
        self.assertTrue(self.last_prompt[-1]["content"].startswith("yes\n\n[Next step:"))

    def test_invented_fee_is_corrected_by_the_model(self):
        session = self.say(self.start(reply("Hello, may I continue?")), "yes", reply("Hi", consent="given")).json()
        response = self.say(session, "fee?", reply("The fee is ₹15,000."), reply("The fee is ₹12,000."))
        self.assertEqual(response.json()["messages"][-1]["text"], "The fee is ₹12,000.")
        self.assertIn("not in the catalogue", self.last_prompt[-1]["content"])

    def test_unknown_course_id_is_ignored(self):
        session = self.say(self.start(reply("Hello, may I continue?")), "yes", reply("Hi", consent="given")).json()
        session = self.say(session, "plc", reply("Try this course.", recommended_course_id="MADE-UP")).json()
        self.assertIsNone(session["course_id"])

    def test_unanswered_question_and_callback_are_recorded(self):
        session = self.say(self.start(reply("Hello, may I continue?")), "yes", reply("Hi", consent="given")).json()
        session = self.say(session, "weekend batch?", reply("I can't confirm that. Shall a counsellor call you?",
                                                            unanswered_question="weekend batch?")).json()
        self.assertEqual(session["unresolved"], ["weekend batch?"])
        session = self.say(session, "yes tomorrow 11", reply("Saved. Thank you!", callback_requested=True,
                                                             callback_preference="tomorrow 11", end_call=True)).json()
        self.assertEqual((session["state"], session["outcome"]), ("closed", "callback_requested"))
        self.assertEqual(session["callback"]["preference"], "tomorrow 11")

    def test_model_failure_gives_a_retry_message(self):
        session = self.start(reply("Hello, may I continue?"))
        session = self.say(session, "yes", OSError("offline"), OSError("offline")).json()
        self.assertEqual((session["messages"][-1]["source"], session["model_status"]), ("fallback", "unavailable"))
        self.assertEqual(session["state"], "consent")

    def test_decline_closes_and_opt_out_blocks_future_calls(self):
        session = self.say(self.start(reply("Hello, may I continue?")), "no", reply("Okay, goodbye.",
                                                                                   consent="declined")).json()
        self.assertEqual((session["state"], session["outcome"]), ("closed", "declined"))
        session = self.start(reply("Hello, may I continue?"))
        self.say(session, "", action="opt_out")
        self.assertTrue(Suppression.objects.filter(contact="9000000042").exists())
        blocked = self.client.post(f"/api/enquiries/{self.lead}/sessions", {}, content_type="application/json")
        self.assertEqual(blocked.status_code, 409)

    def test_stale_revision_is_rejected(self):
        session = self.start(reply("Hello, may I continue?"))
        self.say(session, "yes", reply("Hi", consent="given"))
        self.assertEqual(self.say(session, "again", reply("Hi")).status_code, 409)

    @override_settings(GUIDANCE_LLMS=[LLM, BACKUP])
    def test_backup_model_answers_when_main_is_rate_limited(self):
        session = self.start(reply("Hello, may I continue?"))
        limited = HTTPError(LLM["url"], 429, "Too Many Requests", {}, None)
        session = self.say(session, "yes", limited, reply("Thanks. What did you study?", consent="given")).json()
        self.assertEqual((session["messages"][-1]["source"], session["state"]), ("model", "discovery"))
        self.assertEqual(self.last_model, BACKUP)

    @override_settings(GUIDANCE_LLMS=[LLM, BACKUP])
    def test_backup_model_answers_when_main_is_slow(self):
        def slow_main(messages, llm):
            if llm is LLM:
                time.sleep(0.5)
            return reply("Thanks. What did you study?", consent="given")
        session = self.start(reply("Hello, may I continue?"))
        with mock.patch("guidance.ai.MAIN_WAIT", 0.1), mock.patch("guidance.ai.call_model", side_effect=slow_main) as model:
            session = self.client.post(f"/api/sessions/{session['id']}/turns",
                                       {"action": "message", "text": "yes", "revision": session["revision"]},
                                       content_type="application/json").json()
        self.assertEqual(session["messages"][-1]["text"], "Thanks. What did you study?")
        self.assertEqual(model.call_args.args[1], BACKUP)

    def test_reply_in_mixed_scripts_is_corrected_by_the_model(self):
        session = self.say(self.start(reply("Hello, may I continue?")), "Tamil",
                           reply("வணக்கம்! தொடரலாமா?", language="ta-IN")).json()
        response = self.say(session, "சரி", reply("பொருத்தமான কোর্ஸை தேர்வு செய்யலாம்.", language="ta-IN"),
                            reply("பொருத்தமான கோர்ஸை தேர்வு செய்யலாம்.", language="ta-IN"))
        self.assertEqual(response.json()["messages"][-1]["text"], "பொருத்தமான கோர்ஸை தேர்வு செய்யலாம்.")
        self.assertIn("only Tamil script", self.last_prompt[-1]["content"])

    def test_active_prompt_is_snapshotted_when_a_call_starts(self):
        prompt = AIPrompt.objects.get(owner_id=self.client.session.get("_auth_user_id"))
        prompt.instructions = "User-authored prompt instructions."
        prompt.save()
        session = self.start(reply("Hello, may I continue?"))
        self.assertIn("User-authored prompt instructions.", self.last_prompt[0]["content"])
        self.assertNotIn("prompt_text", session)

    def test_prompt_creation_and_activation_are_scoped_to_the_signed_in_user(self):
        created = self.client.post("/api/prompts", {
            "name": "New call prompt", "instructions": "Speak warmly.", "active": True,
        }, content_type="application/json")
        self.assertEqual(created.status_code, 201)
        prompts = list(AIPrompt.objects.filter(owner_id=self.client.session["_auth_user_id"]).order_by("id"))
        self.assertEqual(sum(prompt.active for prompt in prompts), 1)
        self.assertTrue(prompts[-1].active)

    def test_uploaded_knowledge_is_retrieved_only_for_its_owner(self):
        upload = SimpleUploadedFile("policies.txt", b"Weekend appointments require a counsellor confirmation.")
        response = self.client.post("/api/knowledge", {"document": upload})
        self.assertEqual(response.status_code, 201)
        owner_id = self.client.session["_auth_user_id"]
        passages = knowledge.retrieve("weekend appointments", owner_id)
        self.assertEqual(passages[0]["title"], "policies.txt")
        other_user = get_user_model().objects.create_user(username="other", password="another-safe-password")
        self.assertEqual(knowledge.retrieve("weekend appointments", other_user.id), [])

    def test_retrieved_document_passages_are_added_to_call_model_context(self):
        upload = SimpleUploadedFile("policies.txt", b"Weekend appointments require a counsellor confirmation.")
        self.client.post("/api/knowledge", {"document": upload})
        session = self.start(reply("Hello, may I continue?"))
        self.say(session, "Do weekend appointments need confirmation?",
                 reply("A counsellor can confirm that.", unanswered_question="weekend appointments"))
        self.assertIn("Weekend appointments require a counsellor confirmation.", self.last_prompt[0]["content"])

    def test_call_and_enquiry_data_are_isolated_between_users(self):
        other_user = get_user_model().objects.create_user(username="another", password="another-safe-password")
        other_lead = Enquiry.objects.create(created_by=other_user, name="Other", contact="9000000099", opted_in=True)
        denied = self.client.post(f"/api/enquiries/{other_lead.id}/sessions", {}, content_type="application/json")
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(len(self.client.get("/api/enquiries").json()), 1)

    def test_livekit_token_has_room_limited_permissions(self):
        session = self.start(reply("Hello, may I continue?"))
        session_id = session["id"]
        url = f"/api/sessions/{session_id}/livekit-token"
        self.assertEqual(self.client.post(url, {}, content_type="application/json").status_code, 409)
        session = self.say(session, "", reply("What would you like to learn?"), action="consent").json()
        with mock.patch.dict(os.environ, {
            "LIVEKIT_URL": "https://livekit.example.test",
            "LIVEKIT_API_KEY": "test-key",
            "LIVEKIT_API_SECRET": "test-room-signing-secret-at-least-32-bytes",
        }):
            response = self.client.post(f"/api/sessions/{session['id']}/livekit-token",
                                        {}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        token = response.json()["token"]
        encoded_claims = token.split(".")[1]
        encoded_claims += "=" * (-len(encoded_claims) % 4)
        claims = json.loads(base64.urlsafe_b64decode(encoded_claims))
        self.assertEqual(claims["video"]["canPublishSources"], ["microphone"])
        self.assertFalse(claims["video"]["canPublishData"])
        dispatch = claims["roomConfig"]["agents"][0]
        self.assertEqual(dispatch["agentName"], "course-counsellor")
        metadata = json.loads(dispatch["metadata"])
        self.assertEqual(metadata["session_id"], session_id)
        self.assertEqual(metadata["owner_id"], int(self.client.session["_auth_user_id"]))
        self.assertEqual(claims["video"]["room"], f"guidance-call-{session_id}-{metadata['connection_id']}")
        self.assertEqual(self.client.get(f"/api/sessions/{session_id}").json()["revision"], session["revision"])

    def test_livekit_transcript_uses_saved_prompt_and_documents(self):
        from .voice_worker import record_voice_turn

        session = self.start(reply("Hello, may I continue?"))
        session = self.say(session, "", reply("What would you like to learn?"), action="consent").json()
        owner_id = int(self.client.session["_auth_user_id"])
        upload = SimpleUploadedFile("schedule.txt", b"Weekend appointments require a counsellor confirmation.")
        self.client.post("/api/knowledge", {"document": upload})
        with mock.patch("guidance.ai.call_model", return_value=reply("A counsellor can confirm weekend appointments.")) as model:
            spoken, closed = record_voice_turn(session["id"], owner_id, "Are weekend appointments available?")
        self.assertFalse(closed)
        self.assertEqual(spoken, "A counsellor can confirm weekend appointments.")
        system_message = model.call_args.args[0][0]["content"]
        self.assertIn("Use the supplied context.", system_message)
        self.assertIn("Weekend appointments require a counsellor confirmation.", system_message)
        updated = self.client.get(f"/api/sessions/{session['id']}").json()
        self.assertEqual(updated["revision"], session["revision"] + 1)
        self.assertEqual(updated["messages"][-1]["text"], spoken)



class AuthenticationTests(TestCase):
    def test_dashboard_redirects_to_login_and_register_creates_a_session(self):
        self.assertEqual(self.client.get("/").status_code, 302)
        self.assertEqual(self.client.get("/login").status_code, 200)
        response = self.client.post("/register", {
            "username": "registered",
            "password1": "a-very-safe-password-42",
            "password2": "a-very-safe-password-42",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_registration_rejects_short_passwords(self):
        response = self.client.post("/register", {
            "username": "short-password",
            "password1": "short",
            "password2": "short",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(get_user_model().objects.filter(username="short-password").exists())

    def test_api_post_requires_a_csrf_token(self):
        user = get_user_model().objects.create_user(username="csrf-user", password="a-safe-password-42")
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        response = client.post("/api/enquiries", {"name": "Kavya", "contact": "9000000042"},
                               content_type="application/json")
        self.assertEqual(response.status_code, 403)
