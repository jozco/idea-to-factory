import os
import json
import time
import csv
import io
from datetime import datetime
from typing import Optional
from flask import Flask, render_template, request, redirect, url_for, flash, Response
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('FLASK_SECRET_KEY', 'default-dev-secret-key')

# Database configuration: support Render PostgreSQL or fallback to SQLite
db_url = os.environ.get('DATABASE_URL', 'sqlite:///idea2factory.db')
if db_url and db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql://", 1)

app.config['SQLALCHEMY_DATABASE_URI'] = db_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Initialize Google GenAI client
api_key = os.environ.get('GEMINI_API_KEY')
client = genai.Client(api_key=api_key) if api_key else None

# --- Pydantic Schemas for Structured Gemini Output ---
class BOMItem(BaseModel):
    component: str = Field(description="Name of the hardware component or module.")
    purpose: str = Field(description="Description of what this component does in the system.")
    estimated_unit_cost_usd: float = Field(description="Estimated unit cost in US Dollars.")

class ProductSpecification(BaseModel):
    executive_summary: str = Field(description="Comprehensive executive summary of the hardware/software product idea and its target market.")
    hardware_bom: list[BOMItem] = Field(description="Detailed bill of materials including key components, microcontrollers, sensors, casings, and modules.")
    software_architecture: list[str] = Field(description="List of software architecture layers, firmware frameworks, cloud services, and companion app technologies.")
    manufacturing_steps: list[str] = Field(description="Step-by-step manufacturing and production lifecycle instructions covering rapid prototyping through tooling and mass production.")
    estimated_prototype_cost_usd: float = Field(description="Total estimated cost to build the initial working prototype in USD.")
    mermaid_diagram: Optional[str] = Field(
        default=None,
        description="Valid Mermaid.js graph syntax (e.g. graph TD or flowchart LR) representing the hardware block diagram and software architecture layers. Output raw syntax only without markdown code fences (like ```mermaid) and without unescaped quotes or parentheses inside node labels."
    )

# --- Database Models ---
class Project(db.Model):
    __tablename__ = 'projects'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    raw_idea = db.Column(db.Text, nullable=False)
    executive_summary = db.Column(db.Text, nullable=False)
    hardware_bom = db.Column(db.JSON, nullable=False)
    software_architecture = db.Column(db.JSON, nullable=False)
    manufacturing_steps = db.Column(db.JSON, nullable=False)
    estimated_prototype_cost_usd = db.Column(db.Float, nullable=False)
    mermaid_diagram = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    quotes = db.relationship('ManufacturerQuote', backref='project', lazy=True, cascade="all, delete-orphan")

class ManufacturerQuote(db.Model):
    __tablename__ = 'manufacturer_quotes'
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'), nullable=False)
    manufacturer_name = db.Column(db.String(100), nullable=False)
    company_country = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    estimated_quote_usd = db.Column(db.Float, nullable=False)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

with app.app_context():
    db.create_all()
    try:
        with db.engine.connect() as conn:
            conn.execute(db.text("ALTER TABLE projects ADD COLUMN mermaid_diagram TEXT;"))
            conn.commit()
    except Exception:
        pass

# --- Routes ---
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/generate', methods=['POST'])
def generate():
    title = request.form.get('title', '').strip()
    raw_idea = request.form.get('raw_idea', '').strip()

    if not title or not raw_idea:
        flash('Please provide both a Project Title and a Raw Idea description.', 'error')
        return redirect(url_for('index'))

    if not client:
        flash('GEMINI_API_KEY is not configured on the server. Please set it in environment variables.', 'error')
        return redirect(url_for('index'))

    system_prompt = (
        "You are an elite Senior Hardware & Software Architect and DFM (Design for Manufacturing) Expert. "
        "Your task is to analyze raw product concepts and transform them into professional, rigorous engineering and manufacturing specifications "
        "suitable for contract manufacturers, PCB assemblers, and firmware engineers. "
        "You must also generate valid Mermaid.js diagram syntax (e.g. graph TD or flowchart LR) representing the hardware block diagram "
        "and software architecture layers. Output raw Mermaid syntax only, without any markdown code fences (like ```mermaid) "
        "and without unescaped quotes or parentheses inside node labels."
    )

    user_prompt = f"Project Title: {title}\n\nRaw Product Idea: {raw_idea}\n\nGenerate a comprehensive engineering and manufacturing specification following the required schema."

    def call_gemini_with_retry(model_name):
        for attempt in range(1, 4):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        response_mime_type="application/json",
                        response_schema=ProductSpecification,
                        temperature=0.3,
                    ),
                )
            except Exception as e:
                app.logger.warning(f"Attempt {attempt}/3 with model '{model_name}' failed: {e}")
                
                is_503 = (
                    getattr(e, 'code', None) == 503 or
                    getattr(e, 'status', None) == 'UNAVAILABLE' or
                    '503' in str(e) or
                    'UNAVAILABLE' in str(e).upper()
                )
                
                if model_name == 'gemini-3.5-flash-lite' and is_503:
                    raise e
                    
                if attempt < 3:
                    time.sleep(2)
                    continue
                raise e

    try:
        try:
            response = call_gemini_with_retry('gemini-3.5-flash-lite')
        except Exception as e:
            is_503 = (
                getattr(e, 'code', None) == 503 or
                getattr(e, 'status', None) == 'UNAVAILABLE' or
                '503' in str(e) or
                'UNAVAILABLE' in str(e).upper()
            )
            if is_503:
                app.logger.info("gemini-3.5-flash-lite returned 503 UNAVAILABLE. Falling back to gemini-3.5-flash.")
                response = call_gemini_with_retry('gemini-3.5-flash')
            else:
                raise e
        
        # Parse structured JSON response
        spec_data = json.loads(response.text)

        project = Project(
            title=title,
            raw_idea=raw_idea,
            executive_summary=spec_data.get('executive_summary', ''),
            hardware_bom=spec_data.get('hardware_bom', []),
            software_architecture=spec_data.get('software_architecture', []),
            manufacturing_steps=spec_data.get('manufacturing_steps', []),
            estimated_prototype_cost_usd=float(spec_data.get('estimated_prototype_cost_usd', 0.0)),
            mermaid_diagram=spec_data.get('mermaid_diagram', '')
        )
        db.session.add(project)
        db.session.commit()

        flash('Engineering specification successfully generated!', 'success')
        return redirect(url_for('project_detail', id=project.id))

    except Exception as e:
        app.logger.error(f"Error generating spec with Gemini: {e}")
        flash(f'Error generating specification with Gemini AI: {str(e)}', 'error')
        return redirect(url_for('index'))

@app.route('/project/<int:id>')
def project_detail(id):
    project = db.get_or_404(Project, id)
    return render_template('project.html', project=project)

@app.route('/project/<int:id>/export_bom')
def export_bom(id):
    project = db.get_or_404(Project, id)
    
    output = io.StringIO()
    writer = csv.writer(output)
    
    writer.writerow(['Part Name', 'Category', 'Qty', 'Est. Unit Cost (USD)', 'Total Cost (USD)', 'Notes/Alternatives'])
    
    for item in project.hardware_bom:
        if isinstance(item, dict):
            comp = item.get('component', '')
            purpose = item.get('purpose', '')
            cost = float(item.get('estimated_unit_cost_usd', 0.0))
        else:
            comp = getattr(item, 'component', '')
            purpose = getattr(item, 'purpose', '')
            cost = float(getattr(item, 'estimated_unit_cost_usd', 0.0))
            
        qty = 1
        total_cost = cost * qty
        writer.writerow([comp, purpose, qty, f"{cost:.2f}", f"{total_cost:.2f}", "-"])
        
    output.seek(0)
    
    filename = f"BOM_Project_{project.id}_{project.title.replace(' ', '_')}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename={filename}"}
    )

@app.route('/project/<int:id>/refine', methods=['POST'])
def refine_project(id):
    project = db.get_or_404(Project, id)
    instruction = request.form.get('refinement_instruction', '').strip()

    if not instruction:
        flash('Please provide a refinement instruction.', 'error')
        return redirect(url_for('project_detail', id=id))

    if not client:
        flash('GEMINI_API_KEY is not configured on the server.', 'error')
        return redirect(url_for('project_detail', id=id))

    current_spec = {
        "executive_summary": project.executive_summary,
        "hardware_bom": project.hardware_bom,
        "software_architecture": project.software_architecture,
        "manufacturing_steps": project.manufacturing_steps,
        "estimated_prototype_cost_usd": project.estimated_prototype_cost_usd,
        "mermaid_diagram": project.mermaid_diagram or ""
    }

    system_prompt = (
        "You are an elite Senior Hardware & Software Architect and DFM Expert. "
        "You are refining an existing engineering and manufacturing specification based on user follow-up instructions. "
        "Update the executive summary, hardware BOM, software architecture, manufacturing steps, estimated prototype cost, "
        "and the Mermaid.js diagram to fully incorporate the user's refinement instructions without losing the rest of the context. "
        "Output raw Mermaid syntax only without markdown code fences."
    )

    user_prompt = (
        f"Current Engineering Specification JSON:\n{json.dumps(current_spec, indent=2)}\n\n"
        f"User Refinement Instruction: {instruction}\n\n"
        "Generate the updated comprehensive engineering and manufacturing specification following the required schema."
    )

    try:
        response = client.models.generate_content(
            model='gemini-3.5-flash',
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=ProductSpecification,
                temperature=0.3,
            ),
        )
        spec_data = json.loads(response.text)

        project.executive_summary = spec_data.get('executive_summary', project.executive_summary)
        project.hardware_bom = spec_data.get('hardware_bom', project.hardware_bom)
        project.software_architecture = spec_data.get('software_architecture', project.software_architecture)
        project.manufacturing_steps = spec_data.get('manufacturing_steps', project.manufacturing_steps)
        project.estimated_prototype_cost_usd = float(spec_data.get('estimated_prototype_cost_usd', project.estimated_prototype_cost_usd))
        if spec_data.get('mermaid_diagram'):
            project.mermaid_diagram = spec_data.get('mermaid_diagram')

        db.session.commit()
        flash('Engineering specification successfully refined!', 'success')
        return redirect(url_for('project_detail', id=project.id))

    except Exception as e:
        app.logger.error(f"Error refining spec with Gemini: {e}")
        flash(f'Error refining specification with Gemini AI: {str(e)}', 'error')
        return redirect(url_for('project_detail', id=id))

@app.route('/project/<int:id>/quote', methods=['POST'])
def submit_quote(id):
    project = db.get_or_404(Project, id)
    
    manufacturer_name = request.form.get('manufacturer_name', '').strip()
    company_country = request.form.get('company_country', '').strip()
    email = request.form.get('email', '').strip()
    quote_str = request.form.get('estimated_quote_usd', '').strip()
    message = request.form.get('message', '').strip()

    if not manufacturer_name or not company_country or not email or not quote_str or not message:
        flash('All fields are required to submit a manufacturer quote.', 'error')
        return redirect(url_for('project_detail', id=id))

    try:
        estimated_quote_usd = float(quote_str)
    except ValueError:
        flash('Estimated quote must be a valid number.', 'error')
        return redirect(url_for('project_detail', id=id))

    quote = ManufacturerQuote(
        project_id=project.id,
        manufacturer_name=manufacturer_name,
        company_country=company_country,
        email=email,
        estimated_quote_usd=estimated_quote_usd,
        message=message
    )
    db.session.add(quote)
    db.session.commit()

    flash('Your manufacturing proposal has been submitted successfully!', 'success')
    return redirect(url_for('project_detail', id=id))

@app.route('/projects')
def projects_list():
    query = request.args.get('q', '').strip()
    if query:
        projects = Project.query.filter(
            (Project.title.ilike(f'%{query}%')) | (Project.raw_idea.ilike(f'%{query}%'))
        ).order_by(Project.created_at.desc()).all()
    else:
        projects = Project.query.order_by(Project.created_at.desc()).all()
    return render_template('projects.html', projects=projects, query=query)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    app.run(host='0.0.0.0', port=port, debug=debug_mode)
