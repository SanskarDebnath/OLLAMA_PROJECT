from django.test import SimpleTestCase
from django.urls import reverse

from .rag_utils import _is_low_quality_image_answer, get_available_chat_models, is_model_vision_capable, resolve_chat_model


class RagUtilsTests(SimpleTestCase):
    def test_available_models_contains_at_least_four_entries(self):
        self.assertGreaterEqual(len(get_available_chat_models()), 4)

    def test_vision_model_detection_uses_known_hints(self):
        self.assertTrue(is_model_vision_capable("llava:7b"))
        self.assertFalse(is_model_vision_capable("llama3.2:3b"))

    def test_unknown_requested_model_falls_back_to_default(self):
        fallback = resolve_chat_model("not-installed-model")
        self.assertIn("name", fallback)
        self.assertIn("supports_images", fallback)

    def test_low_quality_image_answers_are_detected(self):
        self.assertTrue(_is_low_quality_image_answer('"'))
        self.assertTrue(_is_low_quality_image_answer("$"))
        self.assertFalse(_is_low_quality_image_answer("This looks like a recruitment notice."))


class PageRoutingTests(SimpleTestCase):
    def test_single_template_routes_render_successfully(self):
        for route_name in ["index", "settings_page", "models_page", "profile_page"]:
            response = self.client.get(reverse(route_name))
            self.assertEqual(response.status_code, 200)
            self.assertTemplateUsed(response, "chatapp/index.html")
