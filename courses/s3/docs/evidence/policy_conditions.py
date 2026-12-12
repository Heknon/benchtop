"""Evidence: bucket policy Deny with aws:SecureTransport and aws:SourceIp; Public Access Block side effect."""
import boto3,json
from botocore.config import Config
def c(ak,sk): return boto3.client('s3',endpoint_url='http://localhost:7480',aws_access_key_id=ak,aws_secret_access_key=sk,region_name='us-east-1',config=Config(s3={'addressing_style':'path'}))
a=c('AKALICE','SKALICE'); b=c('AKBOB','SKBOB')
def t(n,f):
    try: r=f(); print('OK  ',n,str(r)[:80] if r is not None else '')
    except Exception as e: print('FAIL',n,str(e)[:120])
t('pb1-078519 policy',lambda:a.get_bucket_policy(Bucket='pb1-078519')['Policy'])
t('pb1-078519 pab',lambda:a.get_public_access_block(Bucket='pb1-078519')['PublicAccessBlockConfiguration'])
t('pb1-078519 plain put',lambda:a.put_object(Bucket='pb1-078519',Key='plain',Body=b'x') and 'ok')
a.create_bucket(Bucket='sec1-078519'); a.put_object(Bucket='sec1-078519',Key='k',Body=b'x')
allow={"Effect":"Allow","Principal":{"AWS":["arn:aws:iam:::user/bob"]},"Action":["s3:GetObject"],"Resource":["arn:aws:s3:::sec1-078519/*"]}
deny={"Effect":"Deny","Principal":"*","Action":"s3:*","Resource":["arn:aws:s3:::sec1-078519","arn:aws:s3:::sec1-078519/*"],"Condition":{"Bool":{"aws:SecureTransport":"false"}}}
a.put_bucket_policy(Bucket='sec1-078519',Policy=json.dumps({"Version":"2012-10-17","Statement":[allow]}))
t('bob allow only',lambda:b.get_object(Bucket='sec1-078519',Key='k')['Body'].read())
a.put_bucket_policy(Bucket='sec1-078519',Policy=json.dumps({"Version":"2012-10-17","Statement":[allow,deny]}))
t('bob allow+deny http',lambda:b.get_object(Bucket='sec1-078519',Key='k')['Body'].read())
t('owner allow+deny http',lambda:a.get_object(Bucket='sec1-078519',Key='k')['Body'].read())
deny2=dict(deny); deny2["Condition"]={"StringNotEquals":{"aws:SourceIp":"10.9.9.9"}}
deny2={"Effect":"Deny","Principal":"*","Action":"s3:GetObject","Resource":["arn:aws:s3:::sec1-078519/*"],"Condition":{"NotIpAddress":{"aws:SourceIp":"10.9.9.9/32"}}}
a.put_bucket_policy(Bucket='sec1-078519',Policy=json.dumps({"Version":"2012-10-17","Statement":[allow,deny2]}))
t('bob deny by ip',lambda:b.get_object(Bucket='sec1-078519',Key='k')['Body'].read())
t('owner deny by ip',lambda:a.get_object(Bucket='sec1-078519',Key='k')['Body'].read())
t('owner can still delete policy',lambda:a.delete_bucket_policy(Bucket='sec1-078519') and 'ok')
