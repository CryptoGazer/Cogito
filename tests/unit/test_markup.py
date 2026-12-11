import json
import unittest

from most.library.markup import (
    MarkupError,
    SectionContext,
    SkillMarkup,
    build_section_messages,
    markup_section,
    markup_subject,
    parse_markup_json,
    validate_markup,
)


SECTION_RESPONSE = {
    "summary": "The characteristic equation gives the eigenvalues. The null space gives the eigenvectors.",
    "terms": ["eigenvalue", "eigenvector", "characteristic equation", "determinant", "null space"],
    "topics": ["Eigenvalues and eigenvectors"],
    "skills": [{"name": "Solve a characteristic equation"}],
    "prereq_titles": ["Determinants"],
    "same_method_titles": [],
}


class ScriptedChat:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def chat(self, role, messages, *, temperature):
        self.calls.append((role, list(messages), temperature))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


class TestMarkup(unittest.TestCase):
    def test_parses_a_fenced_section_response(self):
        fence = chr(96) * 3
        response = f"{fence}json\n{json.dumps(SECTION_RESPONSE)}\n{fence}"
        markup = parse_markup_json(response)

        self.assertEqual(markup.summary, SECTION_RESPONSE["summary"])
        self.assertEqual(markup.terms, tuple(SECTION_RESPONSE["terms"]))
        self.assertEqual(markup.topics, ("Eigenvalues and eigenvectors",))
        self.assertEqual(markup.skills, (SkillMarkup("Solve a characteristic equation"),))
        self.assertEqual(markup.prereq_titles, ("Determinants",))

    def test_rejects_malformed_fields(self):
        for field, value in [
            ("summary", " "),
            ("terms", ["eigenvalue"] * 5),
            ("terms", ["eigenvalue"]),
            ("topics", "algebra"),
            ("skills", [{"name": 2}]),
            ("prereq_titles", [3]),
            ("same_method_titles", None),
            # a field the model adds is dropped, not rejected (gpt-oss-20b echoes metadata, 2026-12-11):
            # tests/unit/test_markup_terms.py, test_a_field_the_model_adds_is_ignored_not_a_failure
        ]:
            with self.subTest(field=field, value=value), self.assertRaisesRegex(MarkupError, field):
                parse_markup_json(json.dumps({**SECTION_RESPONSE, field: value}))

    def test_missing_required_field_is_rejected(self):
        response = {key: value for key, value in SECTION_RESPONSE.items() if key != "summary"}
        with self.assertRaisesRegex(MarkupError, "summary"):
            parse_markup_json(json.dumps(response))

    def test_syntactically_invalid_json_is_rejected(self):
        with self.assertRaisesRegex(MarkupError, "Invalid JSON"):
            parse_markup_json('{"summary":')

    def test_section_references_must_use_exact_allowed_titles(self):
        markup = parse_markup_json(json.dumps({**SECTION_RESPONSE, "same_method_titles": ["row reduction"]}))
        with self.assertRaisesRegex(MarkupError, "same_method_titles"):
            validate_markup(markup, ["Determinants", "Row Reduction"])

    def test_prompt_keeps_the_section_start_and_bounds_large_context(self):
        context = SectionContext(
            title="Eigenvalues",
            text="Intro: " + "quadratic roots\n" * 800 + "End of section.",
            nearby_titles=("Diagonalization",),
            allowed_titles=("Determinants",) + tuple(f"Other section {i}" for i in range(500)),
        )

        messages, allowed_titles = build_section_messages(context)

        self.assertLess(sum(len(message["content"].encode("utf-8")) for message in messages), 4000)
        self.assertIn("Intro:", messages[1]["content"])
        self.assertIn("Diagonalization", messages[1]["content"])
        self.assertIn("Determinants", allowed_titles)
        self.assertNotIn("Other section 499", allowed_titles)
        self.assertNotIn("End of section.", messages[1]["content"])

    def test_model_gets_one_retry_with_the_validation_error(self):
        client = ScriptedChat(json.dumps({**SECTION_RESPONSE, "summary": None}), json.dumps(SECTION_RESPONSE))
        context = SectionContext("Eigenvalues", "Use the characteristic equation.", allowed_titles=("Determinants",))

        result = markup_section(client, context)

        self.assertEqual(result.prereq_titles, ("Determinants",))
        self.assertEqual([role for role, _, _ in client.calls], ["setup", "setup"])
        self.assertEqual(len(client.calls[0][1]), 2)
        self.assertIn("summary", client.calls[1][1][-1]["content"])

    def test_illegal_section_reference_cannot_sneak_in_on_a_retry(self):
        # A title used twice in a script ("Definition") is not allowed, yet the model sees it nearby.
        # After the retry the unknown reference is dropped and the summary and terms are kept.
        response = json.dumps({**SECTION_RESPONSE, "prereq_titles": ["Eigenvalues", "Determinants"],
                               "same_method_titles": ["Definition"]})
        client = ScriptedChat(response, response)
        context = SectionContext("Eigenvalues", "Use the characteristic equation.",
                                 allowed_titles=("Eigenvalues", "Determinants"))

        result = markup_section(client, context)

        self.assertEqual(result.prereq_titles, ("Determinants",))
        self.assertEqual(result.same_method_titles, ())
        self.assertEqual(result.summary, SECTION_RESPONSE["summary"])
        self.assertEqual(len(client.calls), 2)

    def test_transport_failure_is_left_for_the_job_to_report(self):
        client = ScriptedChat(TimeoutError("model timed out"))

        with self.assertRaises(TimeoutError):
            markup_section(client, SectionContext("Eigenvalues", "Use the characteristic equation."))

        self.assertEqual(len(client.calls), 1)

    def test_subject_markup_validates_vibe_and_clarifying_questions(self):
        client = ScriptedChat(
            '{"vibe": "urgent", "clarifying_questions": []}',
            '{"vibe": "heavy", "clarifying_questions": ["Which chapter is on the exam?"]}',
        )

        result = markup_subject(client, "Linear Algebra", "Prepare for the exam.")

        self.assertEqual(result.vibe, "heavy")
        self.assertEqual(result.clarifying_questions, ("Which chapter is on the exam?",))
        self.assertIn("vibe", client.calls[1][1][-1]["content"])


class SourceLanguageAndPathTest(unittest.TestCase):
    def test_the_model_answers_in_the_language_of_the_section_and_sees_its_parents(self):
        context = SectionContext("Definition", "Ein Rechensystem ist ein offenes System.",
                                 path="Grundlagen › Rechensysteme")
        messages, _ = build_section_messages(context)
        self.assertIn("language of the source text", messages[0]["content"])
        metadata = json.loads(messages[1]["content"].split("\n\nSource text:\n")[0])
        self.assertEqual(metadata["section_path"], "Grundlagen › Rechensysteme")

    def test_an_english_title_over_german_text_does_not_switch_the_language(self):
        # 4 of 191 sections of a German script got English summaries after their English titles (2026-12-10).
        messages, _ = build_section_messages(SectionContext("Device drivers", "Ein Gerätetreiber steuert ein Gerät."))
        self.assertIn("even when the title is in another language", messages[0]["content"])

    def test_the_language_of_the_text_is_named_for_the_model(self):
        # The prompt alone left 3 of 4 such sections in English: the code names the language.
        def language(title, text):
            messages, _ = build_section_messages(SectionContext(title, text))
            return json.loads(messages[1]["content"].split("\n\nSource text:\n")[0]).get("language")

        german = ("Shadow page tables werden bei der Virtualisierung verwendet. Der Hypervisor hält sie mit den "
                  "Seitentabellen des Gastes synchron, und das ist nicht billig.")
        self.assertEqual(language("Shadow page tables", german), "German")
        self.assertEqual(language("Hashing", "The table maps each key to a bucket, and the bucket is a list of "
                                              "entries that share the hash of the key."), "English")
        self.assertEqual(language("Хеширование", "Таблица отображает ключ в корзину, и это список записей, "
                                                 "которые делят один хеш, как и при цепочках."), "Russian")
        self.assertIsNone(language("RSA", "c = m^e mod n"))

    def test_no_path_no_field(self):
        messages, _ = build_section_messages(SectionContext("Eigenvalues", "Use the characteristic equation."))
        self.assertNotIn("section_path", json.loads(messages[1]["content"].split("\n\nSource text:\n")[0]))
