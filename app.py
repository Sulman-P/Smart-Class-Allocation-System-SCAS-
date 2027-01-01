import io, re, math
from datetime import datetime
import numpy as np
import pandas as pd
import streamlit as st
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

st.set_page_config(page_title="KenyaVault Student Reshuffling", page_icon="🏫", layout="wide")
st.markdown("""
<style>
.main .block-container{padding-top:1.4rem}
.hero{background:linear-gradient(120deg,#17365d,#315f91);color:white;padding:1.5rem;border-radius:14px;margin-bottom:1rem}
.hero h1{margin:0}.note{background:#fff8e6;border-left:4px solid #d4a017;padding:.8rem;border-radius:6px}
</style>
<div class="hero"><h1>🏫 KenyaVault Student Reshuffling System</h1>
<p>Jointly balance academic means, gender, boarding status and class sizes.</p></div>
""", unsafe_allow_html=True)

ALIASES = {
 "student id":"Student ID","admno":"Student ID","admission no":"Student ID","admission number":"Student ID",
 "name":"Name","learner name":"Name","student name":"Name",
 "gender":"Gender","sex":"Gender","status":"Status","boarding status":"Status",
 "academic score":"Academic Score","score":"Academic Score","tt mks":"Academic Score",
 "total marks":"Academic Score","marks":"Academic Score"
}
def norm_col(x):
    s=re.sub(r"\s+"," ",str(x).strip().lower())
    return ALIASES.get(s,str(x).strip())
def norm_gender(x):
    if pd.isna(x): return "Unknown"
    s=str(x).strip().lower()
    if s in ("m","male","boy","boys"): return "M"
    if s in ("f","female","girl","girls"): return "F"
    return "Unknown"
def norm_status(x):
    if pd.isna(x): return "Unknown"
    s=re.sub(r"\s+"," ",str(x).strip().lower())
    if s in ("boarder","boarding","boarding student","boarding pupil"): return "Boarder"
    if s in ("day","day scholar","day schooler","day student","day pupil"): return "Day"
    return "Unknown"
def load_data(blob,sheet):
    d=pd.read_excel(io.BytesIO(blob),sheet_name=sheet)
    d.columns=[norm_col(c) for c in d.columns]
    d=d.loc[:,~pd.Index(d.columns).duplicated()].copy()
    needed=["Name","Gender","Status","Academic Score"]
    missing=[c for c in needed if c not in d.columns]
    if missing: raise ValueError("Missing columns: "+", ".join(missing))
    if "Student ID" not in d: d.insert(0,"Student ID",[f"ROW-{i+1:04d}" for i in range(len(d))])
    d=d[["Student ID","Name","Gender","Status","Academic Score"]].copy()
    d["Name"]=d["Name"].fillna("").astype(str).str.strip()
    d["Gender"]=d["Gender"].map(norm_gender)
    d["Status"]=d["Status"].map(norm_status)
    d["Academic Score"]=pd.to_numeric(d["Academic Score"],errors="coerce")
    d=d[(d["Name"]!="") | d["Academic Score"].notna() | d["Student ID"].notna()].copy()
    if d.empty: raise ValueError("No learner records found.")
    if (d["Name"]=="").any(): raise ValueError("At least one learner has a blank name.")
    if d["Academic Score"].isna().any(): raise ValueError("Academic Score has blank or non-numeric values.")
    d["Student ID"]=d["Student ID"].fillna("").astype(str).str.strip()
    d.reset_index(drop=True,inplace=True)
    d.insert(0,"_row",np.arange(len(d)))
    return d

def build_quotas(data,k):
    # Exact per-category quotas, with category remainders placed in streams
    # that currently have the greatest remaining class capacity.
    n=len(data); target=np.full(k,n//k,dtype=int); target[:n%k]+=1
    cats=sorted(set(zip(data.Gender,data.Status)))
    idx={c:np.where((data.Gender.to_numpy()==c[0])&(data.Status.to_numpy()==c[1]))[0] for c in cats}
    cats=[c for c in cats if len(idx[c])]
    q={c:np.full(k,len(idx[c])//k,dtype=int) for c in cats}
    totals=np.sum(np.stack(list(q.values())),axis=0)
    remainders=sorted(cats,key=lambda c:len(idx[c])%k,reverse=True)
    for c in remainders:
        for _ in range(len(idx[c])%k):
            candidates=[s for s in range(k) if totals[s]<target[s]]
            if not candidates: candidates=list(range(k))
            s=min(candidates,key=lambda z:(totals[z],q[c][z],z))
            q[c][s]+=1; totals[s]+=1
    # Correct any residual class-size mismatch by moving category units above floor.
    while not np.array_equal(totals,target):
        low=np.where(totals<target)[0]; high=np.where(totals>target)[0]
        if not len(low) or not len(high): break
        dest,src=int(low[0]),int(high[0])
        movable=[c for c in cats if q[c][src]>len(idx[c])//k]
        if not movable: break
        c=max(movable,key=lambda z:q[z][src])
        q[c][src]-=1; q[c][dest]+=1; totals[src]-=1; totals[dest]+=1
    return cats,idx,q

def stats(a,score,k):
    count=np.bincount(a,minlength=k)
    sums=np.bincount(a,weights=score,minlength=k)
    return sums/np.maximum(count,1),sums,count

def optimise(data,k,seed=2027,restarts=12,iterations=40000):
    score=data["Academic Score"].to_numpy(float)
    cats,idx,quota=build_quotas(data,k)
    rng=np.random.default_rng(seed)
    best=None; best_obj=float("inf")
    for r in range(max(1,restarts)):
        a=np.empty(len(data),dtype=int)
        for c in cats:
            pool=np.repeat(np.arange(k),quota[c])
            if len(pool)!=len(idx[c]): raise RuntimeError("Internal category quota mismatch.")
            rng.shuffle(pool); a[idx[c]]=pool
        means,sums,count=stats(a,score,k); obj=float(np.var(means))
        initial_obj=max(obj, 1e-9)
        for step in range(max(1000,iterations)):
            c=cats[int(rng.integers(len(cats)))]; members=idx[c]
            if len(members)<2: continue
            i,j=rng.choice(members,2,replace=False); x,y=int(a[i]),int(a[j])
            if x==y: continue
            oldx,oldy=sums[x],sums[y]; delta=score[j]-score[i]
            sums[x]+=delta; sums[y]-=delta
            new=float(np.var(sums/count))
            # Scale temperature to the current dataset's score spread. A fixed
            # temperature would be ineffective for high-mark datasets.
            fraction=step/max(1,iterations-1)
            t=max(1e-10, initial_obj*(0.12*(1-fraction)+1e-6))
            accept=new<obj or rng.random()<math.exp(min(0,(obj-new)/t))
            if accept:
                a[i],a[j]=y,x; obj=new
                if obj<best_obj: best_obj=obj; best=a.copy()
            else: sums[x],sums[y]=oldx,oldy
    if best is None: raise RuntimeError("No allocation was generated.")
    # Fast deterministic local search: choose best improving within-category swaps.
    a=best.copy(); means,sums,count=stats(a,score,k); obj=float(np.var(means))
    for _ in range(6000):
        move=None; move_obj=obj
        for c in cats:
            members=idx[c]
            sample=rng.choice(members,min(len(members),65),replace=False) if len(members)>65 else members
            for pos,i in enumerate(sample):
                x=int(a[i])
                for j in sample[pos+1:]:
                    y=int(a[j])
                    if x==y: continue
                    delta=score[j]-score[i]
                    trial=sums.copy(); trial[x]+=delta; trial[y]-=delta
                    v=float(np.var(trial/count))
                    if v+1e-15<move_obj: move=(int(i),int(j),x,y,delta); move_obj=v
        if move is None: break
        i,j,x,y,delta=move; a[i],a[j]=y,x
        sums[x]+=delta; sums[y]-=delta; obj=move_obj
    names=[f"Stream {chr(65+i)}" if i<26 else f"Stream {i+1}" for i in range(k)]
    assigned={}
    rows=[]
    for s,name in enumerate(names):
        part=data.loc[a==s].copy()
        # Competition ranking: equal marks share the same position (1, 1, 3).
        # Learners are displayed from highest to lowest score.
        part["Position"]=part["Academic Score"].rank(method="min",ascending=False).astype(int)
        part=part.sort_values(
            ["Position","Name","Student ID"],
            kind="stable"
        ).reset_index(drop=True)
        assigned[name]=part
        rows.append({"Stream":name,"Learners":len(part),"Boys":int((part.Gender=="M").sum()),
          "Girls":int((part.Gender=="F").sum()),"Unknown Gender":int((part.Gender=="Unknown").sum()),
          "Boarders":int((part.Status=="Boarder").sum()),"Day Scholars":int((part.Status=="Day").sum()),
          "Unknown Status":int((part.Status=="Unknown").sum()),"Total Academic Score":part["Academic Score"].sum(),
          "Class Mean":part["Academic Score"].mean()})
    summary=pd.DataFrame(rows)
    means=summary["Class Mean"].to_numpy()
    metrics={"variance":float(np.var(means)),"range":float(means.max()-means.min()),"std":float(np.std(means))}
    return assigned,summary,metrics

def export_xlsx(assigned,summary,school,grade,teachers,metrics):
    b=io.BytesIO()
    with pd.ExcelWriter(b,engine="openpyxl") as w:
        summary.to_excel(w,sheet_name="Summary",index=False,startrow=3)
        ws=w.sheets["Summary"]
        ws["A1"]=school; ws["A2"]=f"{grade} | RESHUFFLING SUMMARY"
        for row in (1,2):
            ws.merge_cells(start_row=row,start_column=1,end_row=row,end_column=max(8,summary.shape[1]))
            c=ws.cell(row,1); c.font=Font(bold=True,size=15 if row==1 else 13,color="FFFFFF")
            c.fill=PatternFill("solid",fgColor="17365D"); c.alignment=Alignment(horizontal="center")
        for c in ws[4]:
            c.font=Font(bold=True,color="FFFFFF"); c.fill=PatternFill("solid",fgColor="315F91")
        ws.freeze_panes="A5"; ws.auto_filter.ref=f"A4:{get_column_letter(summary.shape[1])}{4+len(summary)}"
        for col in range(1,summary.shape[1]+1): ws.column_dimensions[get_column_letter(col)].width=20
        for stream,part in assigned.items():
            out=part.drop(columns=["_row"],errors="ignore").copy()
            out.insert(0,"No.",np.arange(1,len(out)+1))
            # Position is the academic rank; No. is only the row serial number.
            out["Class Teacher"]=teachers.get(stream,"Not Assigned")
            out["Assigned Stream"]=stream
            out.to_excel(w,sheet_name=stream[:31],index=False,startrow=4)
            sh=w.sheets[stream[:31]]; nc=out.shape[1]; mean=part["Academic Score"].mean()
            boys=int((part.Gender=="M").sum()); girls=int((part.Gender=="F").sum())
            boarders=int((part.Status=="Boarder").sum()); days=int((part.Status=="Day").sum())
            for row in (1,2,3): sh.merge_cells(start_row=row,start_column=1,end_row=row,end_column=nc)
            sh["A1"]=school; sh["A2"]=f"{grade} | {stream.upper()}"
            sh["A3"]=f"CLASS MEAN: {mean:.4f} | LEARNERS: {len(part)} | BOYS: {boys} | GIRLS: {girls} | BOARDERS: {boarders} | DAY SCHOLARS: {days}"
            for row in (1,2,3):
                c=sh.cell(row,1); c.font=Font(bold=True,size=14 if row<3 else 10,color="FFFFFF" if row<3 else "17365D")
                c.fill=PatternFill("solid",fgColor="17365D" if row<3 else "EAF1F8")
                c.alignment=Alignment(horizontal="center",vertical="center",wrap_text=True)
            for c in sh[5]:
                c.font=Font(bold=True,color="FFFFFF"); c.fill=PatternFill("solid",fgColor="315F91")
            sh.freeze_panes="A6"; sh.auto_filter.ref=f"A5:{get_column_letter(nc)}{5+len(part)}"
            for col in range(1,nc+1): sh.column_dimensions[get_column_letter(col)].width=20
            sh.column_dimensions["B"].width=32
        audit=w.book.create_sheet("Balance Audit")
        audit.append(["BALANCE AUDIT"])
        audit.append(["Academic mean variance",metrics["variance"]])
        audit.append(["Academic mean range",metrics["range"]])
        audit.append(["Academic mean standard deviation",metrics["std"]])
        audit.append(["Method","Exact Gender × Status quotas, followed by academic-score swaps within the same category."])
        audit.append(["Interpretation","Variance is minimised, not guaranteed to be exactly zero for every dataset. The reported result is the achieved value."])
        audit.column_dimensions["A"].width=36; audit.column_dimensions["B"].width=100
        for c in audit[1]:
            c.font=Font(bold=True,color="FFFFFF"); c.fill=PatternFill("solid",fgColor="17365D")
        for row in audit.iter_rows(min_row=2):
            for c in row: c.alignment=Alignment(wrap_text=True,vertical="top")
    return b.getvalue()

# ----------------------------- USER INTERFACE --------------------------
st.sidebar.header("⚙️ Configuration")
school=st.sidebar.text_input("School name","MOI FORCES ACADEMY COMPREHENSIVE SCHOOL")
grade=st.sidebar.text_input("Target grade / level","Grade 9")
k=st.sidebar.number_input("Number of streams",min_value=2,max_value=26,value=7,step=1)
seed=st.sidebar.number_input("Random seed",min_value=1,max_value=9999999,value=2027)
restarts=st.sidebar.slider("Optimisation restarts",2,30,12)
iterations=st.sidebar.slider("Iterations per restart",5000,100000,40000,5000)

st.header("1. Upload learner workbook")
st.markdown('<div class="note">Required columns: <b>Name, Gender, Status, Academic Score</b>. Student ID is optional. Use Gender M/F and Status Boarder/Day where possible.</div>',unsafe_allow_html=True)
template=pd.DataFrame({"Student ID":["ST001","ST002","ST003","ST004"],"Name":["Amina Example","Brian Example","Cynthia Example","David Example"],"Gender":["F","M","F","M"],"Status":["Boarder","Day","Day","Boarder"],"Academic Score":[550,552,551,549]})
tb=io.BytesIO()
with pd.ExcelWriter(tb,engine="openpyxl") as w: template.to_excel(w,index=False,sheet_name="Students")
st.download_button("📥 Download Excel template",tb.getvalue(),"kenyavault_student_template.xlsx","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
up=st.file_uploader("Upload Excel workbook (.xlsx)",type=["xlsx"])

if up is not None:
    try:
        blob=up.getvalue()
        xls=pd.ExcelFile(io.BytesIO(blob),engine="openpyxl")
        sheet=st.selectbox("Worksheet",xls.sheet_names)
        data=load_data(blob,sheet)
        st.success(f"{len(data):,} learner records loaded.")
        with st.expander("Preview and data checks"):
            st.dataframe(data.drop(columns="_row"),use_container_width=True,hide_index=True)
            c1,c2,c3=st.columns(3)
            c1.metric("Boys",int((data.Gender=="M").sum()))
            c2.metric("Girls",int((data.Gender=="F").sum()))
            c3.metric("Boarders",int((data.Status=="Boarder").sum()))
            if (data.Gender=="Unknown").any() or (data.Status=="Unknown").any():
                st.warning("Some gender or boarding values are unrecognised. They are balanced as Unknown, not guessed.")
        names=[f"Stream {chr(65+i)}" for i in range(int(k))]
        st.header("2. Class teacher setup")
        st.caption("Set the number of teachers independently of the number of streams. You can add or remove teacher slots, enter names, and assign a teacher to each stream.")
        teacher_count=st.number_input(
            "Number of teachers",
            min_value=0,
            max_value=50,
            value=min(int(k), 7),
            step=1,
            key="teacher_count"
        )
        teacher_names=[]
        if int(teacher_count)>0:
            st.markdown("**Teacher register**")
            teacher_cols=st.columns(min(3,int(teacher_count)))
            for i in range(int(teacher_count)):
                with teacher_cols[i % len(teacher_cols)]:
                    tname=st.text_input(
                        f"Teacher {i+1}",
                        key=f"teacher_name_{i}",
                        placeholder=f"Enter teacher {i+1} name"
                    ).strip()
                    if tname:
                        teacher_names.append(tname)
        st.markdown("**Assign teachers to streams**")
        teachers={}
        options=["Not Assigned"]+teacher_names
        assign_cols=st.columns(min(3,len(names)))
        for i,nm in enumerate(names):
            with assign_cols[i % len(assign_cols)]:
                teachers[nm]=st.selectbox(
                    nm,
                    options,
                    key=f"teacher_assignment_{i}"
                )
        if st.button("⚖️ Generate balanced streams",type="primary",use_container_width=True):
            with st.spinner("Balancing academic means while preserving gender and boarding quotas..."):
                assigned,summary,metrics=optimise(data,int(k),int(seed),int(restarts),int(iterations))
            st.session_state["result"]={"assigned":assigned,"summary":summary,"metrics":metrics,"teachers":teachers,"school":school,"grade":grade}
        if "result" in st.session_state:
            r=st.session_state["result"]; summary=r["summary"]; m=r["metrics"]
            st.header("3. Results")
            a,b,c,d=st.columns(4)
            a.metric("Learners",len(data)); b.metric("Streams",int(k))
            c.metric("Mean variance",f'{m["variance"]:.8f}'); d.metric("Mean range",f'{m["range"]:.4f}')
            st.dataframe(summary,use_container_width=True,hide_index=True)
            st.caption("Gender and boarding counts are fixed by category quotas during score optimisation. Exact zero variance is not mathematically guaranteed.")
            st.subheader("Individual stream lists")
            for nm,part in r["assigned"].items():
                top_score=part["Academic Score"].max()
                last_score=part["Academic Score"].min()
                top_names=", ".join(part.loc[part["Academic Score"]==top_score,"Name"].astype(str).tolist())
                last_names=", ".join(part.loc[part["Academic Score"]==last_score,"Name"].astype(str).tolist())
                with st.expander(f'{nm} | Mean {part["Academic Score"].mean():.4f} | {len(part)} learners'):
                    st.caption(f"Position 1: {top_names} ({top_score:g} marks) | Last position: {int(part['Position'].max())} — {last_names} ({last_score:g} marks)")
                    st.dataframe(part.drop(columns="_row"),use_container_width=True,hide_index=True)
            payload=export_xlsx(r["assigned"],summary,r["school"],r["grade"],r["teachers"],m)
            st.download_button("📥 Download complete reshuffling workbook",payload,
                f"reshuffled_{re.sub(r'[^A-Za-z0-9]+','_',r['grade']).strip('_').lower()}_{datetime.now():%Y%m%d_%H%M%S}.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",type="primary",use_container_width=True)
    except Exception as e:
        st.error(f"Could not process the workbook: {e}")
else:
    st.info("Upload an Excel workbook to begin.")

st.markdown("---")
st.caption("© 2027 KenyaVault Student Reshuffling System")
