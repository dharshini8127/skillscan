"""Local AI Resume Matcher. Run with: python server.py"""
import json, os, time, uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).parent
JOB_DIR = ROOT / "jobs"; JOB_DIR.mkdir(exist_ok=True)
MAX_CANDIDATES = 50_000
SYSTEM_PROMPT = """You are an evidence-based Resume Parser and Job Matching Agent. Analyze only the supplied resume and job description. Never infer, assume, or invent facts. If information is absent, say 'Not mentioned' or 'Insufficient evidence.' For every extraction or requirement match include exact supporting resume text, source section, and page when available. Classify matches only as Strong match, Partial match, Not mentioned, or Concern. Calculate an explainable 0-100 score using must-have 40, experience 25, education/certifications 15, projects/domain 15, evidence completeness 5. Return concise Markdown with Candidate Overview, Requirement Matching, Fit Score, Strengths, Missing/Unclear Information, and Final Recommendation. Do not make a hiring decision."""
CHAT_PROMPT = """You are the AI Recruiter Assistant in a recruitment dashboard. Reply naturally, clearly, and helpfully like a professional conversational assistant. Use only the supplied structured candidate data and the active job description. Do not invent facts, skills, experience, education, certifications, or resume evidence. If the supplied data does not support an answer, say so. Keep answers concise and include an 'Evidence:' sentence referencing the candidate field or evidence snippet when making a factual candidate claim. Do not make hiring decisions; assist the human recruiter."""

def api_request(path, method="GET", data=None, headers=None):
    key = os.environ.get("OPENAI_API_KEY")
    if not key: raise ValueError("OPENAI_API_KEY is not set. Add your key and restart the server.")
    req = Request("https://api.openai.com" + path, data=data, method=method, headers={"Authorization": f"Bearer {key}", **(headers or {})})
    with urlopen(req, timeout=180) as response: return response.read(), response.headers.get_content_type()

def upload_batch_file(content):
    boundary = "----resumeMatcher" + uuid.uuid4().hex; parts = []
    def add(headers, value): parts.extend([f"--{boundary}\r\n".encode(), headers.encode(), b"\r\n\r\n", value, b"\r\n"])
    add('Content-Disposition: form-data; name="purpose"', b"batch")
    add('Content-Disposition: form-data; name="file"; filename="resumes.jsonl"\r\nContent-Type: application/jsonl', content)
    parts.append(f"--{boundary}--\r\n".encode())
    raw, _ = api_request("/v1/files", "POST", b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    return json.loads(raw)

def output_text(body):
    if body.get("output_text"): return body["output_text"]
    return "\n".join(c.get("text", "") for o in body.get("output", []) for c in o.get("content", []) if c.get("type") == "output_text")

class AppHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs): super().__init__(*args, directory=str(ROOT), **kwargs)
    def do_POST(self):
        try:
            payload = self.body()
            if self.path == "/api/analyze": return self.single(payload)
            if self.path == "/api/chat": return self.chat(payload)
            if self.path == "/api/batches": return self.create_batch(payload)
            self.respond(404, {"error": "Not found."})
        except HTTPError as e: self.respond(e.code, {"error": "OpenAI API error: " + e.read().decode(errors="replace")})
        except (URLError, ValueError, KeyError, json.JSONDecodeError) as e: self.respond(400, {"error": str(e)})
    def do_GET(self):
        try:
            if self.path.startswith("/api/batches/") and self.path.endswith("/results"): return self.results(self.path.split("/")[3])
            if self.path.startswith("/api/batches/"): return self.batch_status(self.path.split("/")[3])
            return super().do_GET()
        except HTTPError as e: self.respond(e.code, {"error": "OpenAI API error: " + e.read().decode(errors="replace")})
        except (URLError, ValueError, KeyError, json.JSONDecodeError) as e: self.respond(400, {"error": str(e)})
    def body(self):
        size = int(self.headers.get("Content-Length", "0"))
        if size > 180 * 1024 * 1024: raise ValueError("Upload is too large (maximum 180 MB).")
        return json.loads(self.rfile.read(size))
    def single(self, p):
        resume, jd = p.get("resume", "").strip(), p.get("jobDescription", "").strip()
        if not resume or not jd: raise ValueError("Provide both a resume and job description.")
        raw, _ = api_request("/v1/responses", "POST", json.dumps({"model":os.environ.get("OPENAI_MODEL","gpt-4.1-mini"),"input":[{"role":"system","content":SYSTEM_PROMPT},{"role":"user","content":f"RESUME:\n{resume}\n\nJOB DESCRIPTION:\n{jd}"}]}).encode(), {"Content-Type":"application/json"})
        self.respond(200, {"report": output_text(json.loads(raw))})
    def chat(self, p):
        message = str(p.get("message", "")).strip()
        context = p.get("context", {})
        if not message: raise ValueError("Enter a chat message.")
        raw, _ = api_request("/v1/responses", "POST", json.dumps({
            "model": os.environ.get("OPENAI_MODEL", "gpt-4.1-mini"),
            "input": [
                {"role": "system", "content": CHAT_PROMPT},
                {"role": "user", "content": "DASHBOARD DATA (authoritative):\n" + json.dumps(context, ensure_ascii=False) + "\n\nRECRUITER QUESTION:\n" + message},
            ],
        }).encode(), {"Content-Type":"application/json"})
        self.respond(200, {"reply": output_text(json.loads(raw))})
    def create_batch(self, p):
        candidates, jd = p.get("candidates", []), p.get("jobDescription", "").strip()
        if not jd or not candidates: raise ValueError("Provide a job description and at least one candidate.")
        if len(candidates) > MAX_CANDIDATES: raise ValueError(f"This app accepts at most {MAX_CANDIDATES:,} resumes per batch.")
        seen, lines, mapping = set(), [], {}
        for pos, row in enumerate(candidates, 1):
            resume, candidate_id = str(row.get("resume", "")).strip(), str(row.get("id", pos)).strip() or str(pos)
            if not resume: continue
            unique_id, n = candidate_id, 2
            while unique_id in seen: unique_id = f"{candidate_id}-{n}"; n += 1
            seen.add(unique_id); mapping[unique_id] = candidate_id
            lines.append(json.dumps({"custom_id":unique_id,"method":"POST","url":"/v1/responses","body":{"model":os.environ.get("OPENAI_MODEL","gpt-4.1-mini"),"input":[{"role":"system","content":SYSTEM_PROMPT},{"role":"user","content":f"RESUME:\n{resume}\n\nJOB DESCRIPTION:\n{jd}"}]}}))
        if not lines: raise ValueError("No non-empty resume text was found.")
        uploaded = upload_batch_file("\n".join(lines).encode())
        raw, _ = api_request("/v1/batches", "POST", json.dumps({"input_file_id":uploaded["id"],"endpoint":"/v1/responses","completion_window":"24h","metadata":{"app":"resume-matcher","candidates":str(len(lines))}}).encode(), {"Content-Type":"application/json"})
        batch = json.loads(raw); (JOB_DIR / f"{batch['id']}.json").write_text(json.dumps({"mapping":mapping,"created_at":time.time()}), encoding="utf-8")
        self.respond(201, {"id":batch["id"],"status":batch["status"],"count":len(lines)})
    def batch_status(self, bid):
        raw, _ = api_request(f"/v1/batches/{bid}"); b = json.loads(raw)
        self.respond(200, {"id":b["id"],"status":b["status"],"counts":b.get("request_counts",{}),"output_file_id":b.get("output_file_id")})
    def results(self, bid):
        raw, _ = api_request(f"/v1/batches/{bid}"); batch = json.loads(raw)
        if not batch.get("output_file_id"): raise ValueError("Results are not available yet. Check status again later.")
        content, _ = api_request(f"/v1/files/{batch['output_file_id']}/content")
        mapping = json.loads((JOB_DIR / f"{bid}.json").read_text(encoding="utf-8"))["mapping"]; rows = []
        for line in content.decode().splitlines():
            result = json.loads(line); response = result.get("response", {}); body = response.get("body", {})
            rows.append({"candidate_id":mapping.get(result.get("custom_id"),result.get("custom_id")),"status_code":response.get("status_code"),"report":output_text(body),"error":result.get("error")})
        self.respond(200, {"batch_id":bid,"results":rows})
    def respond(self, status, data):
        encoded = json.dumps(data).encode(); self.send_response(status); self.send_header("Content-Type","application/json; charset=utf-8"); self.send_header("Content-Length",str(len(encoded))); self.end_headers(); self.wfile.write(encoded)

if __name__ == "__main__":
    print("Open http://localhost:8000 in your browser")
    ThreadingHTTPServer(("127.0.0.1",8000), AppHandler).serve_forever()
