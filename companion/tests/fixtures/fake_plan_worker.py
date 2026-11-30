"""Fake per-call Python plan worker used ONLY in offline PDFTR Docker acceptance."""
import json
import sys


def translated(input_messages):
    last_user=next((m['content'] for m in reversed(input_messages) if m['role']=='user'),'')
    prefix='日本語の数式配置検証。'
    def map_text(s): return prefix+str(s).replace('where ','ここで、')
    if '## Here is the input:\n\n' in last_user:
        batch=json.loads(last_user.split('## Here is the input:\n\n')[-1].strip())
        return json.dumps([{'id':item['id'],'output':map_text(item.get('input',''))} for item in batch],ensure_ascii=False)
    if 'Input:\n\n' in last_user:
        return map_text(last_user.split('Input:\n\n')[-1])
    return map_text(last_user)


def main():
    action=sys.argv[-1]
    data=json.loads(sys.stdin.read() or '{}')
    if action=='status':
        value={'status':'connected','sharing':True,'profileId':'fake-plan-local-integration'}
    elif action=='models':
        value=[{'slug':'synthetic-native-test'}]
    elif action=='infer':
        if data.get('model')!='synthetic-native-test': raise RuntimeError('Fake must not be used for any real model')
        value={'text':translated(data['input'])}
    else:
        raise RuntimeError('Unsupported synthetic command')
    print(json.dumps({'ok':True,'value':value},ensure_ascii=False))


if __name__=='__main__':
    main()
