import time, requests, pika, subprocess
API="http://localhost:15672/api"; A=("guest","guest"); run="run-spike2"
for n in ("rmq1","rmq2","rmq3"):
    subprocess.run(["docker","compose","-f","/home/user/rabbitmq-lab/deploy/cluster/compose.yaml","exec","-T",n,"rabbitmqctl","eval","application:set_env(rabbit, channel_tick_interval, 2000)."],capture_output=True)
requests.put(f"{API}/vhosts/{run}",auth=A)
requests.put(f"{API}/policies/{run}/ct",auth=A,json={"pattern":"^slow$","definition":{"consumer-timeout":3000},"apply-to":"queues"})
c=pika.BlockingConnection(pika.ConnectionParameters("localhost",virtual_host=run));ch=c.channel()
ch.queue_declare("slow",durable=True);ch.basic_publish("","slow",b"s")
got=[];ch.basic_consume("slow",lambda c_,m,p,b:got.append(m.redelivered))
t=time.time();err=None
try:
    while time.time()-t<20: c.process_data_events(0.5)
except Exception as e: err=e
print("delivered",got,"after",round(time.time()-t,1),"s ->",err)
requests.delete(f"{API}/vhosts/{run}",auth=A)
