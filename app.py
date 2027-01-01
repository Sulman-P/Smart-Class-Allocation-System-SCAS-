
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
                with st.expander(f'{nm} | Mean {part["Academic Score"].mean():.4f} | {len(part)} learners'):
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




