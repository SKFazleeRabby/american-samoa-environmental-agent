import unittest
from ai_drought_agent.app.config.model_factory import ModelFactory


class ModelFactoryTest(unittest.TestCase):
    def test_low_model_returns_response(self):
        model = ModelFactory.get("low")
        response = model.invoke("Explain meteorological drought in two short sentences.")

        self.assertIsInstance(response.content, str)
        self.assertTrue(response.content.strip(), "Model returned an empty response")

if __name__ == "main":
    unittest.main()