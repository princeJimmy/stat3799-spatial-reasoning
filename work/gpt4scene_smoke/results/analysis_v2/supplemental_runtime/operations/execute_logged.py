import datetime,json,pathlib,subprocess,sys,time
root=pathlib.Path('/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计/work/gpt4scene_smoke/results/analysis_v2')
logs=root/'execution_logs';logs.mkdir(exist_ok=True)
label=sys.argv[1];args=sys.argv[2:];t=time.monotonic()
started=datetime.datetime.now(datetime.timezone.utc).isoformat()
path=logs/(label+'.log')
if path.exists():raise SystemExit('operation_log_exists_use_new_label_for_authorized_resume')
with path.open('w') as log:
 proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
 for line in proc.stdout:
  log.write(line);log.flush();sys.stdout.write(line);sys.stdout.flush()
 code=proc.wait()
entry={'label':label,'command':args,'started_at':started,'finished_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'elapsed_seconds':round(time.monotonic()-t,3),'exit_code':code}
with (logs/'operations.jsonl').open('a') as out:out.write(json.dumps(entry,ensure_ascii=False)+'\n')
print(json.dumps({'operation_complete':label,'exit_code':code,'elapsed_seconds':entry['elapsed_seconds']}),flush=True)
raise SystemExit(code)
