import unittest
from unittest.mock import patch, MagicMock
import json
import app

class TestGeminiRetryAndFallback(unittest.TestCase):
    def setUp(self):
        app.app.config['TESTING'] = True
        app.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.app.test_client()
        with app.app.app_context():
            app.db.create_all()

    def test_index_page(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Idea Studio (Builder)', response.data)
        self.assertIn(b'Quick Text Input', response.data)
        self.assertIn(b'Inspire Me (Randomize Stack)', response.data)

    def tearDown(self):
        with app.app.app_context():
            app.db.drop_all()

    @patch('app.client')
    @patch('time.sleep', return_value=None)
    def test_generate_success_on_first_attempt(self, mock_sleep, mock_genai_client):
        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "executive_summary": "Test summary",
            "hardware_bom": [{"component": "MCU", "purpose": "Control", "estimated_unit_cost_usd": 5.0}],
            "software_architecture": ["Firmware"],
            "manufacturing_steps": ["Assembly"],
            "estimated_prototype_cost_usd": 100.0,
            "mermaid_diagram": "graph TD\nMCU --> Sensors"
        })
        mock_genai_client.models.generate_content.return_value = mock_response

        response = self.client.post('/generate', data={
            'title': 'Test Project',
            'raw_idea': 'Test Idea'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'graph TD', response.data)
        self.assertIn(b'Visual System Architecture Diagram', response.data)
        mock_genai_client.models.generate_content.assert_called_once()
        args, kwargs = mock_genai_client.models.generate_content.call_args
        self.assertEqual(kwargs.get('model'), 'gemini-3.5-flash-lite')

    @patch('app.client')
    @patch('time.sleep', return_value=None)
    def test_generate_retry_on_transient_error(self, mock_sleep, mock_genai_client):
        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "executive_summary": "Test summary",
            "hardware_bom": [{"component": "MCU", "purpose": "Control", "estimated_unit_cost_usd": 5.0}],
            "software_architecture": ["Firmware"],
            "manufacturing_steps": ["Assembly"],
            "estimated_prototype_cost_usd": 100.0
        })
        
        # First call fails with 500 error, second succeeds
        mock_genai_client.models.generate_content.side_effect = [
            Exception("500 Internal Server Error"),
            mock_response
        ]

        response = self.client.post('/generate', data={
            'title': 'Test Project',
            'raw_idea': 'Test Idea'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_genai_client.models.generate_content.call_count, 2)
        mock_sleep.assert_called_once_with(2)

    @patch('app.client')
    @patch('time.sleep', return_value=None)
    def test_generate_fallback_on_503_unavailable(self, mock_sleep, mock_genai_client):
        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "executive_summary": "Fallback summary",
            "hardware_bom": [{"component": "MCU", "purpose": "Control", "estimated_unit_cost_usd": 5.0}],
            "software_architecture": ["Firmware"],
            "manufacturing_steps": ["Assembly"],
            "estimated_prototype_cost_usd": 100.0
        })

        # Lite returns 503 UNAVAILABLE, Flash succeeds
        mock_503_error = Exception("503 UNAVAILABLE Service unavailable")
        setattr(mock_503_error, 'code', 503)
        setattr(mock_503_error, 'status', 'UNAVAILABLE')

        mock_genai_client.models.generate_content.side_effect = [
            mock_503_error,
            mock_response
        ]

        response = self.client.post('/generate', data={
            'title': 'Test Project',
            'raw_idea': 'Test Idea'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_genai_client.models.generate_content.call_count, 2)
        
        calls = mock_genai_client.models.generate_content.call_args_list
        self.assertEqual(calls[0].kwargs.get('model'), 'gemini-3.5-flash-lite')
        self.assertEqual(calls[1].kwargs.get('model'), 'gemini-3.5-flash')

    def test_export_bom_csv(self):
        with app.app.app_context():
            project = app.Project(
                title='CSV Test Project',
                raw_idea='Test idea for CSV',
                executive_summary='Summary',
                hardware_bom=[{'component': 'ESP32', 'purpose': 'Microcontroller', 'estimated_unit_cost_usd': 4.50}],
                software_architecture=['FreeRTOS'],
                manufacturing_steps=['SMT'],
                estimated_prototype_cost_usd=4.50
            )
            app.db.session.add(project)
            app.db.session.commit()
            project_id = project.id

        response = self.client.get(f'/project/{project_id}/export_bom')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'text/csv')
        self.assertIn(b'ESP32', response.data)
        self.assertIn(b'Microcontroller', response.data)
        self.assertIn(b'4.50', response.data)

    @patch('app.client')
    def test_refine_project(self, mock_genai_client):
        with app.app.app_context():
            project = app.Project(
                title='Refine Test Project',
                raw_idea='Test idea',
                executive_summary='Initial summary',
                hardware_bom=[{'component': 'MCU', 'purpose': 'Control', 'estimated_unit_cost_usd': 5.0}],
                software_architecture=['Firmware'],
                manufacturing_steps=['Assembly'],
                estimated_prototype_cost_usd=5.0,
                mermaid_diagram='graph TD\nMCU --> Sensors'
            )
            app.db.session.add(project)
            app.db.session.commit()
            project_id = project.id

        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "executive_summary": "Refined summary",
            "hardware_bom": [{"component": "Nordic MCU", "purpose": "BLE", "estimated_unit_cost_usd": 3.0}],
            "software_architecture": ["Zephyr RTOS"],
            "manufacturing_steps": ["SMT"],
            "estimated_prototype_cost_usd": 3.0,
            "mermaid_diagram": "graph TD\nNordic --> Sensors"
        })
        mock_genai_client.models.generate_content.return_value = mock_response

        response = self.client.post(f'/project/{project_id}/refine', data={
            'refinement_instruction': 'Switch microcontroller to Nordic'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Refined summary', response.data)
        self.assertIn(b'Nordic MCU', response.data)
        self.assertIn(b'Zephyr RTOS', response.data)

if __name__ == '__main__':
    unittest.main()
