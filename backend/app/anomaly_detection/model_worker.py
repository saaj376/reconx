"""Isolated optional-model execution. JSON IPC only; bounded by caller timeout."""
import json,sys
from app.anomaly_detection.models import train,predict
if __name__=='__main__':
    request=json.load(sys.stdin)
    result=train(request['rows'],request['configuration']) if request['operation']=='train' else predict(request['rows'],request['artifact'])
    json.dump(result,sys.stdout,allow_nan=False)
