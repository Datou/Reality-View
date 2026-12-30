"""Local parking simulator. Sensor capture and control run independently of RV queries."""
import argparse
import base64
import copy
import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import traceback

import cv2
import numpy as np
import torch

from entry_drive import HERE, Aisle, StreamEncoder, Clip, exchange, camera
from entry_bench import bind
from geometry640_sensors import orbit_camera
from shared_live import decoder
from vehicle_display import Scene


def orbit(yaw, pitch):
    k=(pitch-10)/80
    a=math.radians(17.31+(90-17.31)*k)
    distance=18.58+(24.4-18.58)*k
    return orbit_camera(yaw,back_m=distance*math.cos(a),up_m=distance*math.sin(a),pitch_deg=pitch)


def encode(rgb, png=False):
    ext,options=('.png',[cv2.IMWRITE_PNG_COMPRESSION,2]) if png else ('.jpg',[cv2.IMWRITE_JPEG_QUALITY,94])
    ok,buf=cv2.imencode(ext,rgb[:,:,::-1],options)
    if not ok:raise RuntimeError('Frame encoding failed')
    return base64.b64encode(buf).decode('ascii')


def bev_image(state,path):
    sem,occ=state['drive'].cpu().numpy()
    palette=np.uint8([[17,29,43],[43,61,78],[255,176,79],[227,112,158],[245,116,103],
                      [201,210,216],[249,238,189],[235,99,102],[124,141,170],[69,172,134]])
    pic=palette[sem]
    pic[(occ==1)&(sem==0)]=[33,53,72]
    pic[(occ==2)&(sem<=1)]=[126,137,164]
    # +/- 20 m laterally and +/- 11.25 m longitudinally, 25 cm per BEV cell.
    pic=cv2.resize(pic[83:173,48:208],(640,360),interpolation=cv2.INTER_NEAREST)
    for u in range(0,641,80):cv2.line(pic,(u,0),(u,359),(55,74,92))
    for v in range(20,360,80):cv2.line(pic,(0,v),(639,v),(55,74,92))
    if len(path)>1:
        pts=np.rint(np.asarray(path)*[16,-16]+[320,180]).astype(np.int32)
        cv2.polylines(pic,[pts],False,(41,162,255),6,cv2.LINE_AA)
    cv2.fillConvexPoly(pic,np.int32([[306,212],[306,154],[320,144],[334,154],[334,212]]),(234,242,250))
    cv2.rectangle(pic,(310,160),(330,171),(64,84,111),-1)
    return encode(pic,True)


class Lab:
    def __init__(self,seed,side):
        self.seed,self.side=seed,side
        self.cv=threading.Condition()
        self.generation=self.revision=0
        self.packet=self.pose=self.output=None
        self.running=False
        self.error=''
        self.threads=[]

    def start(self):
        self.enc=StreamEncoder()
        self.net=decoder()
        torch.cuda.synchronize()
        for fun in [self.drive,self.display]:
            th=threading.Thread(target=self.guard,args=(fun,),daemon=True)
            self.threads.append(th)
            th.start()

    def guard(self,fun):
        try:fun()
        except Exception as exc:
            traceback.print_exc()
            with self.cv:
                self.error=str(exc) or type(exc).__name__
                self.running=False
                self.cv.notify_all()

    def control(self,req):
        action=req['action']
        with self.cv:
            if action=='reset':
                self.generation+=1
                self.packet=self.pose=self.output=None
                self.running=False
            elif action in ('play','pause'):
                self.running=action=='play' and bool(self.packet) and not self.packet['done']
            elif action=='auto':
                self.pose=None
            elif action=='orbit':
                yaw,pitch=float(req['yaw']),float(req['pitch'])
                if not math.isfinite(yaw+pitch):raise ValueError()
                self.pose=((yaw+180)%360-180,min(90,max(10,pitch)))
            else:raise ValueError()
            self.revision+=1
            self.cv.notify_all()

    @torch.inference_mode()
    def drive(self):
        while True:
            session=self.generation
            with tempfile.TemporaryDirectory(prefix='rv-lab-') as folder:
                d=Path(folder)
                cmd=['node',str(HERE/'entry_sim.mjs'),folder,str(self.seed),'city',self.side,'landscape']
                with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf8') as proc:
                    try:
                        meta=json.loads(proc.stdout.readline())
                        meta['frames']=[]
                        p=Aisle()
                        p.limit=29.
                        self.enc.reset()
                        control=switch=None
                        for t in range(155):
                            if t>4:
                                with self.cv:
                                    self.cv.wait_for(lambda:self.running or session!=self.generation)
                            if session!=self.generation:break
                            stamp=time.perf_counter()
                            f=exchange(proc,controls=control)
                            if f.get('crash'):raise RuntimeError('Simulation collision')
                            meta['frames'].append(f)
                            if t<4:
                                control=dict(steer=0,throttle=0,brake=.7)
                                continue
                            if t==4:
                                (d/'index.json').write_text(json.dumps(meta))
                                (d/'ranges.bin').write_bytes(b''.join((d/f'{i}.bin').read_bytes() for i in range(5)))
                                clip=Clip(d)
                                clip.idx=meta
                                clip.ranges=list(clip.ranges.copy())
                            else:
                                clip.ranges.append(np.fromfile(d/f'{t}.bin',np.uint16).reshape(128,1024))
                            clip.n=t+1
                            state=self.enc.encode(clip,t,'day')
                            phase,control,path=p.step(state,f)
                            if p.reverse and switch is None:switch=t
                            elapsed=0 if switch is None else (t-switch)/clip.hz
                            done=t==154 or phase in ('parked','obstacle','no_clear_bay')
                            job=dict(session=session,t=t,state=state,frame=f,phase=phase,path=path,
                                     policy=copy.copy(p),elapsed=elapsed,done=done,
                                     ready=torch.cuda.current_stream().record_event())
                            with self.cv:
                                if session!=self.generation:break
                                self.packet=job
                                if done:self.running=False
                                self.revision+=1
                                self.cv.notify_all()
                            if done:break
                            time.sleep(max(0,1/clip.hz-(time.perf_counter()-stamp)))
                        exchange(proc,end=True)
                    finally:
                        proc.stdin.close()
            with self.cv:self.cv.wait_for(lambda:session!=self.generation)

    @torch.inference_mode()
    def display(self):
        last=None
        revision=-1
        stream=torch.cuda.Stream()
        with torch.cuda.stream(stream):
            while True:
                with self.cv:
                    self.cv.wait_for(lambda:self.packet is not None and self.revision!=revision)
                    job,pose,revision=self.packet,self.pose,self.revision
                start=time.perf_counter()
                s=job['state']
                if job is not last:
                    if last is None or last['session']!=job['session']:scene=Scene(environment=True)
                    stream.wait_event(job['ready'])
                    bind(s,stream)
                    scene.update(s,job['frame'])
                    bev=bev_image(s,job['path'])
                    last=job
                cam=orbit(*pose) if pose else camera(job['elapsed'])
                _,hud=scene.parking(s,self.net,cam,job['policy'],job['path'],job['phase'])
                jpeg=encode(hud.cpu().numpy())
                out=dict(id=revision,frame=job['t'],phase=job['phase'],rv=jpeg,bev=bev,
                         yaw=pose[0] if pose else 0,pitch=round(cam[2]['pitch_down_deg'],1),
                         speed=round(job['frame']['can']['speed']*3.6,1),auto=pose is None,
                         ms=round((time.perf_counter()-start)*1000),done=job['done'])
                with self.cv:
                    if job['session']==self.generation:
                        self.output=out
                        self.cv.notify_all()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def reply(self,content,mime='application/json'):
        if not isinstance(content,bytes):content=json.dumps(content).encode()
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(content)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        try:self.wfile.write(content)
        except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):pass

    def do_GET(self):
        if self.path=='/':return self.reply((HERE/'parking_web.html').read_bytes(),'text/html; charset=utf-8')
        if not self.path.startswith('/frame/'):return self.send_error(404)
        try:after=int(self.path.split('/')[-1])
        except ValueError:return self.send_error(400)
        with lab.cv:
            lab.cv.wait_for(lambda:lab.error or (lab.output and lab.output['id']>after),timeout=1.)
            obj=lab.output
            data=dict(running=lab.running,error=lab.error)
            if obj and obj['id']>after:data.update(obj)
        self.reply(data)

    def do_POST(self):
        if self.path!='/control':return self.send_error(404)
        if self.headers.get('Origin')!=f'http://127.0.0.1:{self.server.server_port}':
            return self.send_error(403)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=256:raise ValueError()
            lab.control(json.loads(self.rfile.read(n)))
        except (KeyError,ValueError,TypeError):return self.send_error(400)
        self.reply({'ok':True})


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--port',type=int,default=8795)
    ap.add_argument('--seed',type=int,default=552819)
    ap.add_argument('--side',choices=['left','right'],default='right')
    args=ap.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    lab=Lab(args.seed,args.side)
    lab.start()
    print(f'http://127.0.0.1:{args.port}/',flush=True)
    server.serve_forever()
