from datetime import datetime, timezone
from pathlib import Path
import logging
import uuid
from fastapi import APIRouter, Depends, File, UploadFile, HTTPException
from bson import ObjectId
from bson.errors import InvalidId
from ..auth import get_current_user
from ..config import settings
from ..db import resumes, job_analyses
from ..services.parser import ALLOWED, extract_text, clean_text, parse_resume
from ..services.skills import detect_skills
from ..services.analyzer import score_resume, match_job
from ..services.llm import generate_recommendations, generate_llm_job_analysis, llm_status

router=APIRouter(prefix="/api/resume", tags=["resume"])
logger = logging.getLogger(__name__)
BASE=Path(__file__).resolve().parents[2]/"uploads"
BASE.mkdir(parents=True,exist_ok=True)

def find_owned_resume(resume_id: str, user_id: str):
    try:
        object_id = ObjectId(resume_id)
    except InvalidId:
        raise HTTPException(404, "Resume not found") from None

    resume = resumes.find_one({"_id": object_id, "user_id": user_id})
    if resume is None:
        raise HTTPException(404, "Resume not found")
    return resume

@router.post("/upload", status_code=201)
def upload(file:UploadFile=File(...), user=Depends(get_current_user)):
    ext=Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED: raise HTTPException(400,"Only PDF and DOCX resumes are supported")
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = file.file.read(max_bytes + 1)
    if not data: raise HTTPException(400,"The uploaded file is empty")
    if len(data)>max_bytes: raise HTTPException(413,f"File exceeds {settings.max_upload_mb} MB")
    uid=str(uuid.uuid4()); path=BASE/f"{user['id']}_{uid}{ext}"
    try:
        path.write_bytes(data); text=clean_text(extract_text(str(path)))
    except Exception:
        path.unlink(missing_ok=True)
        logger.warning("Resume extraction failed", exc_info=True)
        raise HTTPException(422, "Could not parse the resume") from None
    if len(text)<80: path.unlink(missing_ok=True); raise HTTPException(422,"The resume contains too little readable text")
    parsed=parse_resume(text); skills=detect_skills(text); analysis=score_resume(text,parsed,skills)
    recs=generate_recommendations(text,parsed,analysis,settings)
    doc={"user_id":user["id"],"filename":file.filename,"stored_path":str(path),"extracted_text":text,"parsed_data":parsed,"skills":skills,"analysis":analysis,"recommendations":recs,"ai":llm_status(settings),"created_at":datetime.now(timezone.utc)}
    result=resumes.insert_one(doc)
    return {"id":str(result.inserted_id),"filename":file.filename,"score":analysis["overall"],"ats_score":analysis["ats"],"skills":skills,"ai":doc["ai"]}

@router.get("")
def list_resumes(user=Depends(get_current_user)):
    items=[]
    for r in resumes.find({"user_id":user["id"]}).sort("created_at",-1):
        items.append({"id":str(r["_id"]),"filename":r["filename"],"score":r.get("analysis",{}).get("overall",0),"ats_score":r.get("analysis",{}).get("ats",0),"created_at":r["created_at"],"ai":r.get("ai",{"provider":"local"})})
    return items

@router.get("/{resume_id}")
def get_resume(resume_id:str,user=Depends(get_current_user)):
    r = find_owned_resume(resume_id, user["id"])
    r["id"]=str(r.pop("_id")); r.pop("stored_path",None); r.pop("extracted_text",None)
    return r

@router.delete("/{resume_id}")
def delete_resume(resume_id:str,user=Depends(get_current_user)):
    r = find_owned_resume(resume_id, user["id"])
    try: Path(r.get("stored_path","")).unlink(missing_ok=True)
    except: pass
    resumes.delete_one({"_id":r["_id"], "user_id":user["id"]})
    job_analyses.delete_many({
        "resume_id": {"$regex": f"^{r['_id']}$", "$options": "i"},
        "user_id": user["id"],
    })
    return {"message":"Resume deleted"}

@router.post("/{resume_id}/analyze")
def analyze(resume_id:str,user=Depends(get_current_user)):
    r = find_owned_resume(resume_id, user["id"])
    return {"id":resume_id,"analysis":r["analysis"],"skills":r["skills"],"parsed_data":{k:v for k,v in r["parsed_data"].items() if k!="raw_text"},"recommendations":r["recommendations"],"ai":r.get("ai")}

@router.post("/{resume_id}/job-match")
def job_match(resume_id:str, body:dict, user=Depends(get_current_user)):
    job = body.get("jobDescription")
    if not isinstance(job, str):
        raise HTTPException(400, "Please provide a job description with at least 50 characters")
    job = job.strip()
    if len(job)<50: raise HTTPException(400,"Please provide a job description with at least 50 characters")
    r = find_owned_resume(resume_id, user["id"])
    result=match_job(r["extracted_text"],job)
    llm=generate_llm_job_analysis(r["extracted_text"],job,settings)
    result["llm_analysis"]=llm; result["ai"]={"provider":"openai" if llm else "local","llm_used":bool(llm)}
    doc={"user_id":user["id"],"resume_id":str(r["_id"]),"job_description":job,"result":result,"created_at":datetime.now(timezone.utc)}
    saved=job_analyses.insert_one(doc)
    result["id"]=str(saved.inserted_id)
    return result
