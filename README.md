# Idea2Factory 🏭🤖

Idea2Factory is a production-ready Python Flask web application that transforms raw product ideas into structured engineering and manufacturing specifications for hardware and software manufacturers. Powered by the **Gemini 2.5 Flash** model via the official `google-genai` SDK and **Tailwind CSS**.

---

## Features

1. **AI Spec Generator (`/`)**:
   - Submit a Project Title and Raw Idea description.
   - Leverages `gemini-2.5-flash` with structured Pydantic `response_schema` to generate professional DFM specifications.
   - Returns an executive summary, hardware Bill of Materials (BOM) with unit cost estimates, software architecture layers, manufacturing steps (prototyping vs mass production), and total estimated prototype cost.

2. **Project Specification Page (`/project/<int:id>`)**:
   - Clean, scannable engineering document layout for manufacturers.
   - Includes a "Submit Manufacturer Quote / Proposal" form where EMS providers and assemblers can submit quotes, MOQs, lead times, and contact information.

3. **Explore Directory (`/projects`)**:
   - Browse and search all generated project specifications.

---

## Local Development Setup

### 1. Clone & Setup Virtual Environment
```bash
git clone https://github.com/your-username/idea-to-factory.git
cd idea-to-factory

python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

### 3. Configure Environment Variables
Copy `.env.example` to `.env` and add your Gemini API key:
```bash
cp .env.example .env
```
Edit `.env` and set your `GEMINI_API_KEY`:
```env
GEMINI_API_KEY=your_actual_gemini_api_key_here
```

### 4. Run the Application
```bash
python app.py
```
Open `http://localhost:5000` in your browser.

---

## Render.com Deployment

Idea2Factory is fully configured for seamless deployment on [Render.com](https://render.com) using the included `render.yaml` blueprint.

1. Push your repository to GitHub.
2. Log in to Render and click **New > Blueprint**.
3. Connect your repository. Render will automatically detect `render.yaml` and provision:
   - A Python Web Service running Gunicorn (`gunicorn app:app`).
   - A managed PostgreSQL database (`idea2factory-db`).
4. Set your `GEMINI_API_KEY` environment variable in the Render Dashboard.
5. Deploy!
