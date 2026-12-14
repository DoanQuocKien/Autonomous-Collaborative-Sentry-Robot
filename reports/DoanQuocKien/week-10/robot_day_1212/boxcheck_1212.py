import time,cv2
from sentry.net.discover import resolve
from sentry.net.zmq_rx import ZMQReceiver
from sentry.perception.obstacle import ObstacleDetector
from sentry.nav.explore import ExploreSettings, Explorer
ip=resolve('auto');det=ObstacleDetector.from_config(camera_pose_path='calib/camera_pose_tower_1212_1.json',floor_type='glossy')
s=ExploreSettings();ex=Explorer(s,det.geometry.size)
rx=ZMQReceiver(ip=ip);rx.start()
try:
    f=None
    for _ in range(40):
        f=rx.read(timeout=1.0)
        if f is not None: break
    H,W=f.frame_bgr.shape[:2];print('frame',W,H,'unresolved_bottom line y=',int(s.unresolved_bottom*H),'stop_m',s.stop_m)
    for k in range(3): f=rx.read(timeout=1.0) or f
    obs=det(f.frame_bgr,time.time(),mode='explore',floor_type='glossy')
    im=f.frame_bgr.copy();cv2.line(im,(0,int(s.unresolved_bottom*H)),(W,int(s.unresolved_bottom*H)),(0,255,255),1)
    for i,o in enumerate(obs.obstacles):
        x0,y0,x1,y1=[int(v) for v in o.detection.xyxy]
        g=o.ground
        near=(g is not None and g.distance_m<s.stop_m) or (g is None and (o.rejection in('bottom_truncated','border_truncated') or y1>=s.unresolved_bottom*H))
        print('obstacle %d: class %s conf %.2f box (%d,%d)-(%d,%d) ground %s rejection %s -> %s'%(i,getattr(o.detection,'cls',getattr(o.detection,'class_id','?')),getattr(o.detection,'conf',getattr(o.detection,'confidence',0)),x0,y0,x1,y1,'none' if g is None else 'dist %.2f m left %.2f m'%(g.distance_m,g.left_m),o.rejection,'BLOCKS the start check' if near else 'ok'))
        cv2.rectangle(im,(x0,y0),(x1,y1),(0,0,255) if near else (0,255,0),2);cv2.putText(im,str(i),(x0+4,y0+22),cv2.FONT_HERSHEY_SIMPLEX,0.8,(255,255,255),2)
    print('n obstacles',len(obs.obstacles),'blocked by Explorer.blocking:',ex.blocking(obs))
    cv2.imwrite(r'C:/Users/admin/AppData/Local/Temp/claude/s/626197433697/scratchpad/boxcheck.jpg',im)
finally:
    try: rx.stop()
    except Exception as e: print('stop',e)
