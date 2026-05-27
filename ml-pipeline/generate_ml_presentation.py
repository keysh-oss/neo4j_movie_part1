from pathlib import Path
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
SOURCE_RECAP = ROOT / "Neo4j_AI_Upload_Presentation copy.pptx"
OUTPUT_PPT = ROOT / "ML_Clean_Train_Neo4j_Overview.pptx"


def add_title(slide, title, subtitle=""):
    title_box = slide.shapes.add_textbox(Inches(0.6), Inches(0.3), Inches(12), Inches(0.8))
    tf = title_box.text_frame
    tf.text = title
    tf.paragraphs[0].font.size = Pt(34)
    tf.paragraphs[0].font.bold = True
    tf.paragraphs[0].font.color.rgb = RGBColor(0x0B, 0x3D, 0x91)

    if subtitle:
        subtitle_box = slide.shapes.add_textbox(Inches(0.6), Inches(1.15), Inches(12), Inches(0.55))
        stf = subtitle_box.text_frame
        stf.text = subtitle
        stf.paragraphs[0].font.size = Pt(16)
        stf.paragraphs[0].font.color.rgb = RGBColor(0x44, 0x44, 0x44)


def add_bullets(slide, bullets, left=0.8, top=1.9, width=11.5, height=4.8, font_size=20):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.clear()
    for i, b in enumerate(bullets):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = b
        p.level = 0
        p.font.size = Pt(font_size)
        p.font.color.rgb = RGBColor(0x22, 0x22, 0x22)


def add_flow_nodes(slide, title, nodes, top=2.0):
    add_title(slide, title)
    left = 0.6
    box_w = 1.38
    gap = 0.24
    y = top
    for i, node in enumerate(nodes):
        x = left + i * (box_w + gap)
        shape = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(box_w), Inches(1.0))
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor(0xE8, 0xF0, 0xFE)
        shape.line.color.rgb = RGBColor(0x0B, 0x3D, 0x91)

        tf = shape.text_frame
        tf.text = node
        tf.paragraphs[0].font.size = Pt(12)
        tf.paragraphs[0].font.bold = True
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER

        if i < len(nodes) - 1:
            arrow = slide.shapes.add_shape(
                MSO_AUTO_SHAPE_TYPE.RIGHT_ARROW,
                Inches(x + box_w + 0.02),
                Inches(y + 0.32),
                Inches(0.18),
                Inches(0.30),
            )
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = RGBColor(0x0B, 0x3D, 0x91)
            arrow.line.color.rgb = RGBColor(0x0B, 0x3D, 0x91)


def get_recap_points(path: Path):
    points = []
    if not path.exists():
        return ["Previous project deck not found in workspace."]

    prs = Presentation(str(path))
    for idx, slide in enumerate(prs.slides):
        if idx >= 3:
            break
        for shape in slide.shapes:
            text = getattr(shape, "text", "")
            text = " ".join(text.split())
            if text and len(text) > 8:
                points.append(text)
            if len(points) >= 6:
                break
        if len(points) >= 6:
            break

    if not points:
        points = ["Recap content extracted from prior Neo4j AI Upload presentation."]

    # keep concise
    return points[:4]


def main():
    prs = Presentation()
    # widescreen
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # 1. Title
    s1 = prs.slides.add_slide(prs.slide_layouts[6])
    add_title(s1, "Data cleaning using Machine Learning and prediction model", "Data cleaning workflow, model training, prediction model, and Neo4j graph upload")
    add_bullets(
        s1,
        [
            "Scope: CSV/XLSX ingest → clean → train → predict → upload to Neo4j (network)",
            "Use case: Telco churn risk segmentation with AI suggestions in chat agent",
            "Deck length: 8 slides (including recap + flow diagrams)",
        ],
        top=2.2,
        font_size=19,
    )

    # 2. Recap
    s2 = prs.slides.add_slide(prs.slide_layouts[6])
    add_title(s2, "Recap from Previous Deck", f"Source: {SOURCE_RECAP.name}")
    recap = [f"• {p}" for p in get_recap_points(SOURCE_RECAP)]
    add_bullets(s2, recap, top=2.0, font_size=18)

    # 3. End-to-end flow diagram
    s3 = prs.slides.add_slide(prs.slide_layouts[6])
    add_flow_nodes(
        s3,
        "End-to-End Functional Flow",
        [
            "Upload File",
            "Pandas Ingest",
            "Cleaning Rules",
            "Feature Prep",
            "Train 3+ Models",
            "Pick Best",
            "Predict",
            "Neo4j Upload",
            "Chat AI Insights",
        ],
        top=2.3,
    )
    add_bullets(s3, ["UI now supports one-click ML run and artifact review/download."], top=4.5, font_size=16)

    # 4. Cleaning process slide
    s4 = prs.slides.add_slide(prs.slide_layouts[6])
    add_title(s4, "Data Cleaning Process")
    add_bullets(
        s4,
        [
            "Schema normalization: all columns converted to snake_case",
            "Blank/null cleanup: standardized null handling + strict row-drop rule",
            "Telco categorical normalization: Yes/No mapping for service columns",
            "Duplicate removal + datetime parsing + deterministic fill strategies",
            "Output artifacts: cleaned_data.csv + final_trained_data.csv",
        ],
        top=1.9,
        font_size=18,
    )

    # 5. Algorithms used
    s5 = prs.slides.add_slide(prs.slide_layouts[6])
    add_title(s5, "Algorithms Used for Prediction")
    add_bullets(
        s5,
        [
            "1) RandomForestClassifier (scikit-learn)",
            "2) GradientBoostingClassifier (scikit-learn)",
            "3) CatBoostClassifier (CatBoost)",
            "Optional: XGBoost when available in environment",
            "Selection metric: best weighted F1 on holdout test split",
        ],
        top=2.0,
        font_size=19,
    )

    # 6. ML structure and training
    s6 = prs.slides.add_slide(prs.slide_layouts[6])
    add_flow_nodes(
        s6,
        "ML Structure & Training Pipeline",
        [
            "Column Split",
            "Imputation",
            "OneHot Encode",
            "Train/Test Split",
            "Train Models",
            "Evaluate",
            "Best Model",
        ],
        top=2.2,
    )
    add_bullets(
        s6,
        [
            "Numeric: median imputation; Categorical: frequent-value imputation + one-hot",
            "Training output includes metrics, best model, and prediction datasets",
        ],
        top=4.4,
        font_size=16,
    )

    # 7. Neo4j upload (customer-centric)
    s7 = prs.slides.add_slide(prs.slide_layouts[6])
    add_title(s7, "Customer-Centric Neo4j Graph Upload")
    add_bullets(
        s7,
        [
            "Core node: Customer(customer_id)",
            "Dimension nodes: Contract, PaymentMethod, InternetService, Gender",
            "Status nodes: ChurnStatus (actual) + PredictedChurnStatus (model output)",
            "ServiceState nodes for Partner/Dependents/Phone/Streaming/Support attributes",
            "Relationship examples: USES_CONTRACT, PAYS_VIA, HAS_PREDICTED_CHURN",
            "Upload gate before Neo4j write: row count, clean ratio, min F1 threshold",
        ],
        top=1.9,
        font_size=17,
    )

    # 8. Prediction insights + AI suggestions
    s8 = prs.slides.add_slide(prs.slide_layouts[6])
    add_title(s8, "Prediction Consumption & AI Suggestions")
    add_bullets(
        s8,
        [
            "Chat route now auto-detects churn-risk intent and routes to ML insights engine",
            "Endpoint: POST /api/ml/suggest (segment risk + recommendations)",
            "UI supports: upload → clean/train → review final trained data → upload to Neo4j",
            "Artifacts for review: cleaned_data.csv, predictions.csv, final_trained_data.csv, model_metrics.json",
            "Next step: add dashboard KPIs and scheduled model retraining cadence",
        ],
        top=2.0,
        font_size=18,
    )

    OUTPUT_PPT.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUTPUT_PPT))
    print(f"Created: {OUTPUT_PPT}")


if __name__ == "__main__":
    main()
