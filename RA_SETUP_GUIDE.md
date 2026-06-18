# Slab & Beam Concrete Estimation — Setup Guide (for RA)

This package contains **SlabVersion6**, **BeamVersion6**, and the combined **web UI** so you can run slab and beam take-offs on your Windows PC.

---

## 1. What you received (SharePoint folder)

| Folder / file | Purpose |
|---------------|---------|
| `SlabVersion6/` | Slab DXF → concrete & shuttering (CLI + engine) |
| `BeamVersion6/` | Beam DXF → concrete & shuttering (CLI) |
| `webapp/` | Combined browser UI (slab + beam tabs) |
| `data reference/` | Test DXF drawings (inside each version folder) |
| `BeamExpectedOutput/` | Reference BOQ Excel for beam validation |
| `.env.example` | Template for API key (copy to `.env`) |
| `RA_SETUP_GUIDE.md` | This file |

**Do not share** your personal `.env` file (contains API keys).

---

## 2. Prerequisites

- **Windows 10/11**
- **Python 3.10+** — install from [python.org](https://www.python.org/downloads/) and tick **“Add Python to PATH”**
- **Microsoft Excel** (to open output `.xlsx` reports)

---

## 3. One-time setup

Open **PowerShell** and run:

```powershell
# 1) Go to the folder you copied from SharePoint
cd "C:\path\to\Slab & Beam Concrete Estimation"

# 2) Create virtual environment (use SlabVersion6 venv for everything)
cd SlabVersion6
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install python-docx

# 3) API key (slab LLM features only — beam runs without it)
cd ..
copy .env.example .env
# Edit .env in Notepad and set:  DEEPSEEK_API_KEY=your_key_here
# Ask Nishanth for the project key if needed.
```

---

## 4. Run the web UI (recommended)

From the **repo root** (folder containing `webapp`, `SlabVersion6`, `BeamVersion6`):

```powershell
cd SlabVersion6
.venv\Scripts\activate
cd ..
SlabVersion6\.venv\Scripts\python.exe webapp\app.py
```

Open in browser: **http://127.0.0.1:5000**

| Tab | Steps |
|-----|--------|
| **Slab estimation** | Upload `.dxf` → Analyze → Review → Generate Excel |
| **Beam estimation** | Upload `.dxf` → set default B/D (mm) → Estimate → Download Excel |

---

## 5. Run from command line (optional)

### Slab

```powershell
cd SlabVersion6
.venv\Scripts\activate
$env:PYTHONPATH="src"
python src/run_slab_estimation.py --use-llm `
  --dxf "data reference\Slab Test\Slab -04 Test.dxf" `
  --output "Output\TestOutput\Slab -04 Test_estimate.xlsx"
```

### Beam

```powershell
cd BeamVersion6
$env:PYTHONPATH="src"
..\SlabVersion6\.venv\Scripts\python.exe src/run_beam_estimation.py `
  --dxf "data reference\Beam Test\Beam -04 Test.dxf" `
  --output "Output\TestOutput\Beam -04 Test_estimate.xlsx"
```

Outputs appear under each version’s `Output\` folder.

---

## 6. Test drawings included

**Slab (SlabVersion6\data reference\Slab Test\)**  
- `Slab -04 Test.dxf`  
- `Slab -03 test.dxf`  
- `With LLM\Slab-04_terrace.dxf`  
- `With LLM\Slab -04 Test - Without Note.dxf`

**Beam (BeamVersion6\data reference\Beam Test\)**  
- `Beam -04 Test.dxf`  
- `BeamTAG_I_ST1.dxf`  
- `Beam_Test_005_Terrace.dxf`

**Reference BOQ:** `BeamVersion6\BeamExpectedOutput\BeamTest4_EO.xlsx`

---

## 7. Validation reports (Word)

After filling model vs estimator numbers:

```powershell
SlabVersion6\.venv\Scripts\python.exe SlabVersion6\scripts\build_model_validation_report_docx.py
SlabVersion6\.venv\Scripts\python.exe BeamVersion6\scripts\build_model_validation_report_docx.py
```

Reports: `SlabVersion6\docs\Model_Validation_Report.docx`, `BeamVersion6\docs\Model_Validation_Report.docx`

---

## 8. Troubleshooting

| Issue | Fix |
|-------|-----|
| `python` not found | Reinstall Python with “Add to PATH”, or use `py -3` instead of `python` |
| Slab LLM errors | Check `.env` has valid `DEEPSEEK_API_KEY`; or uncheck “Use LLM” in web UI |
| Port 5000 in use | Close other apps or edit `webapp/app.py` port to `5001` |
| DXF not found | Use full path or place file under `data reference\` |
| Module not found | Activate venv and `pip install -r SlabVersion6\requirements.txt` |

---

## 9. Contact

Questions or new test drawings → **Nishanth** (project owner).
