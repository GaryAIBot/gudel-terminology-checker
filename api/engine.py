import csv, hashlib, io, re, unicodedata
from pathlib import Path

STATUS_MAP={"Vorzugsbenennung":"preferred","Alternative Benennung":"alternative","Verbotene Benennung":"forbidden"}
TERM_RE=re.compile(r'\s*([^"\r\n]+?)\s*\((Vorzugsbenennung|Alternative Benennung|Verbotene Benennung)\)')

def normalise(value:str)->str:
    return " ".join(unicodedata.normalize("NFKC",value).casefold().split())

def parse_english(value:str):
    return [{"text":m.group(1).strip(),"status":STATUS_MAP[m.group(2)]} for m in TERM_RE.finditer(value or "")]

def parse_german(label:str,status_value:str):
    """Activate German labels only when the export assigns one unambiguous status."""
    statuses=[mapped for source,mapped in STATUS_MAP.items() if source in (status_value or "")]
    if not label.strip() or len(statuses)!=1:
        return []
    return [{"text":label.strip(),"status":statuses[0]}]

def parse_csv(content:bytes):
    text=content.decode("utf-8-sig")
    rows=list(csv.DictReader(io.StringIO(text,newline=""),delimiter=";"))
    concepts=[]; terms=[]; ambiguous=0
    for row in rows:
        english_terms=parse_english(row.get("Lexikoneintrag (en-US)",""))
        german_status=row.get("Status (de-CH)","")
        is_ambiguous=sum(german_status.count(k) for k in STATUS_MAP)>1
        ambiguous+=int(is_ambiguous)
        concept={"id":row.get("ID",""),"label":row.get("Lexikoneintrag (de-CH)",""),"sap":row.get("Kurzbezeichnung (SAP)",""),"example":row.get("Beispielsatz",""),"department":row.get("Abteilung",""),"domain":row.get("Technischer Bereich",""),"part_of_speech":row.get("Wortart",""),"german_status":german_status,"needs_review":is_ambiguous,"raw":row,"terms":[]}
        language_terms=[("en-US",t) for t in english_terms]+[("de-CH",t) for t in parse_german(concept["label"],german_status)]
        for language,term in language_terms:
            item={**term,"language":language,"normalised":normalise(term["text"]),"concept_id":concept["id"],"concept":concept["label"],"sap":concept["sap"],"part_of_speech":concept["part_of_speech"],"department":concept["department"],"domain":concept["domain"],"example":concept["example"],"source":"Güdel TermBank"}
            concept["terms"].append(item); terms.append(item)
        concepts.append(concept)
    checksum=hashlib.sha256(content).hexdigest()
    english=[t for t in terms if t["language"]=="en-US"]
    german=[t for t in terms if t["language"]=="de-CH"]
    return {"concepts":concepts,"terms":terms,"checksum":checksum,"stats":{"records":len(rows),"concepts":len(concepts),"english_terms":len(english),"german_terms":len(german),"active_terms":len(terms),"preferred":sum(t["status"]=="preferred" for t in english),"forbidden":sum(t["status"]=="forbidden" for t in english),"alternative":sum(t["status"]=="alternative" for t in english),"german_preferred":sum(t["status"]=="preferred" for t in german),"german_forbidden":sum(t["status"]=="forbidden" for t in german),"german_alternative":sum(t["status"]=="alternative" for t in german),"ambiguous_german_records":ambiguous}}

def edit_distance(a:str,b:str,limit=2):
    if abs(len(a)-len(b))>limit: return limit+1
    prev=list(range(len(b)+1))
    for i,ca in enumerate(a,1):
        cur=[i]
        for j,cb in enumerate(b,1): cur.append(min(cur[-1]+1,prev[j]+1,prev[j-1]+(ca!=cb)))
        if min(cur)>limit: return limit+1
        prev=cur
    return prev[-1]

def typo_findings(text:str,terms:list,language:str,occupied:list):
    """Report conservative one-edit misspellings of glossary words (length >= 5)."""
    dictionary={}
    for term in terms:
        if term["language"]!=language: continue
        for word in re.findall(r"[^\W\d_]+",term["text"],re.UNICODE):
            key=normalise(word)
            if len(key)>=5: dictionary.setdefault(key,term)
    findings=[]
    for match in re.finditer(r"[^\W\d_]+",text,re.UNICODE):
        word=normalise(match.group())
        if len(word)<5 or word in dictionary or any(match.start()<x[1] and match.end()>x[0] for x in occupied): continue
        candidates=[(edit_distance(word,target,1),target,term) for target,term in dictionary.items() if abs(len(word)-len(target))<=1 and target[0]==word[0]]
        candidates=[x for x in candidates if x[0]==1]
        if not candidates: continue
        candidates.sort(key=lambda x:(x[0],x[1]))
        _,replacement,term=candidates[0]
        findings.append({"matched_text":match.group(),"status":"misspelled","severity":"warning","start_offset":match.start(),"end_offset":match.end(),"concept_id":term["concept_id"],"concept":term["concept"],"suggested_replacements":[replacement],"context":text[max(0,match.start()-55):min(len(text),match.end()+55)].strip(),"department":term["department"],"technical_domain":term["domain"],"source":term["source"]})
    return findings

def check_text(text:str, terms:list, language="en-US", include_preferred=False, include_alternatives=True, include_misspellings=True):
    candidates=[]
    for term in terms:
        if term["language"]!=language: continue
        if term["status"]=="preferred" and not include_preferred: continue
        if term["status"]=="alternative" and not include_alternatives: continue
        pattern=r"(?<!\w)"+re.escape(term["text"]).replace(r"\ ",r"\s+")+r"(?!\w)"
        for m in re.finditer(pattern,text,re.IGNORECASE|re.UNICODE):
            preferred=[t["text"] for t in terms if t["concept_id"]==term["concept_id"] and t["language"]==language and t["status"]=="preferred"]
            candidates.append({"matched_text":m.group(),"status":term["status"],"severity":{"forbidden":"error","alternative":"advisory","preferred":"compliant"}[term["status"]],"start_offset":m.start(),"end_offset":m.end(),"concept_id":term["concept_id"],"concept":term["concept"],"suggested_replacements":preferred,"context":text[max(0,m.start()-55):min(len(text),m.end()+55)].strip(),"department":term["department"],"technical_domain":term["domain"],"source":term["source"]})
    candidates.sort(key=lambda x:(x["start_offset"],-(x["end_offset"]-x["start_offset"])))
    findings=[]
    for item in candidates:
        if any(item["start_offset"]<x["end_offset"] and item["end_offset"]>x["start_offset"] for x in findings): continue
        findings.append(item)
    if include_misspellings:
        findings.extend(typo_findings(text,terms,language,[(x["start_offset"],x["end_offset"]) for x in findings]))
        findings.sort(key=lambda x:x["start_offset"])
    return findings

DATA_PATH=Path(__file__).resolve().parents[1]/"data"/"GenericReport_TermBank_24-11-2026.csv"
GLOSSARY=parse_csv(DATA_PATH.read_bytes())
