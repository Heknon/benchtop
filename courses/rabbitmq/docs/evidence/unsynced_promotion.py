import pika, requests, subprocess, time
API="http://localhost:15673/api"; AUTH=("guest","guest")
def dc(*a): return subprocess.run(["docker","compose","-f","/home/user/rabbitmq-lab/deploy/cluster/compose.yaml",*a],capture_output=True,text=True).stdout.strip()[-60:]
r=requests.get(f"{API}/queues/%2F/mq.orders",auth=AUTH).json()
print("leader",r["node"],"mirrors",r.get("slave_nodes"),"synced",r.get("synchronised_slave_nodes"),flush=True)
leader=r["node"].split("@")[1]
other=[n for n in ["rmq1","rmq2","rmq3"] if n!=leader][0]
port={"rmq1":5672,"rmq2":5673,"rmq3":5674}[other]
print(dc("exec","-T",leader,"rabbitmqctl","stop_app")); time.sleep(4)
c=pika.BlockingConnection(pika.ConnectionParameters("localhost",port));ch=c.channel()
try: print("count via",other,ch.queue_declare("mq.orders",passive=True).method.message_count)
except Exception as e: print("while leader stopped:",str(e)[:160])
c.close()
print(dc("exec","-T",leader,"rabbitmqctl","start_app")); time.sleep(8)
c=pika.BlockingConnection(pika.ConnectionParameters("localhost",port));ch=c.channel()
print("after leader back:",ch.queue_declare("mq.orders",passive=True).method.message_count)
