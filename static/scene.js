import * as THREE from './vendor/three.module.min.js';
import {OrbitControls} from './vendor/OrbitControls.js';
const host=document.getElementById('terrain-scene');
if(host){
 try {
  const renderer=new THREE.WebGLRenderer({antialias:true});renderer.setPixelRatio(Math.min(devicePixelRatio,2));renderer.setSize(host.clientWidth,host.clientHeight);renderer.setClearColor(0xeaf1ec);host.append(renderer.domElement);
  const scene=new THREE.Scene();scene.fog=new THREE.Fog(0xeaf1ec,2200,4500);
  const camera=new THREE.PerspectiveCamera(42,host.clientWidth/host.clientHeight,1,6500);camera.position.set(1100,950,1250);
  const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.maxPolarAngle=Math.PI*.49;controls.minDistance=200;controls.maxDistance=3300;
  scene.add(new THREE.HemisphereLight(0xffffff,0x61755a,2.4));const sun=new THREE.DirectionalLight(0xfff3cf,2.6);sun.position.set(-500,1100,600);scene.add(sun);
  let houses=[],flat=false,down=null;
  const raycaster=new THREE.Raycaster(),pointer=new THREE.Vector2();
  const info=document.getElementById('map-info');
  function elem(tag,text,cls){let e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e}
  function show(b){info.replaceChildren(elem('span','房屋档案','eyebrow'),elem('h2',b.name),elem('p',b.verified?'位置标记为已核验':'建筑为示意位置，非测绘成果','muted'));for(const h of b.households){let a=elem('a',`${h.code} · 户主 ${h.head} · ${h.people}人`,'household-link');a.href=h.url;info.append(a)}}
  Promise.all([fetch('/static/terrain.json').then(r=>r.json()),fetch('/map/data/').then(r=>r.json())]).then(([terrain,data])=>{
    let n=terrain.grid,w=terrain.width_m,d=terrain.depth_m,min=terrain.min_m;
    function elevation(x,z){let fx=Math.max(0,Math.min(n-1,(x/w+.5)*(n-1))),fz=Math.max(0,Math.min(n-1,(z/d+.5)*(n-1)));let ix=Math.floor(fx),iz=Math.floor(fz);return terrain.heights[iz*n+ix]-min}
    const geometry=new THREE.PlaneGeometry(w,d,n-1,n-1);geometry.rotateX(-Math.PI/2);const positions=geometry.attributes.position,colors=[];
    for(let i=0;i<positions.count;i++){let x=positions.getX(i),z=positions.getZ(i);let h=elevation(x,z);positions.setY(i,h);let color=new THREE.Color().setHSL(.26,.20,Math.max(.30,.66-h/1300));colors.push(color.r,color.g,color.b)}
    geometry.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));geometry.computeVertexNormals();
    scene.add(new THREE.Mesh(geometry,new THREE.MeshStandardMaterial({vertexColors:true,roughness:1,side:THREE.DoubleSide})));
    const wire=new THREE.WireframeGeometry(geometry);const wiremesh=new THREE.LineSegments(wire,new THREE.LineBasicMaterial({color:0x91a88a,transparent:true,opacity:.13}));scene.add(wiremesh);
    for(const b of data.buildings){let group=new THREE.Group();const x=b.x,z=b.y;group.position.set(x,elevation(x,z)+2,z);let height=b.height*2.5;
      const body=new THREE.Mesh(new THREE.BoxGeometry(28,height,23),new THREE.MeshStandardMaterial({color:0xc6af83,roughness:.8}));body.position.y=height/2;group.add(body);
      const roofGeo=new THREE.CylinderGeometry(0,24,12,4,1);roofGeo.rotateY(Math.PI/4);const roof=new THREE.Mesh(roofGeo,new THREE.MeshStandardMaterial({color:0x485c54,roughness:.95}));roof.scale.z=.8;roof.position.y=height+4;group.add(roof);
      const door=new THREE.Mesh(new THREE.BoxGeometry(5,10,1),new THREE.MeshStandardMaterial({color:0x48645d}));door.position.set(0,5,12);group.add(door);
      for(const mesh of group.children){mesh.userData.building=b;houses.push(mesh)}scene.add(group);
    }
    controls.target.set(0,elevation(0,0)+45,0);controls.update();
    document.getElementById('terrain-caption').textContent=`真实高程样本范围 ${Math.round(terrain.min_m)}—${Math.round(terrain.max_m)} 米；建筑位置和外观为示意，不能用作测绘。`;
    const note=elem('div','Mapzen Terrain Tiles · SRTM/GMTED2010 courtesy of USGS','terrain-attribution');host.append(note);
  }).catch(()=>{host.replaceChildren(elem('p','三维场景加载失败，可继续使用下方离线户档案示意。','message error'))});
  host.addEventListener('pointerdown',e=>down=[e.clientX,e.clientY]);host.addEventListener('pointerup',e=>{if(!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>5)return;const rect=renderer.domElement.getBoundingClientRect();pointer.set((e.clientX-rect.left)/rect.width*2-1,-(e.clientY-rect.top)/rect.height*2+1);raycaster.setFromCamera(pointer,camera);const hit=raycaster.intersectObjects(houses)[0];if(hit)show(hit.object.userData.building)});
  document.getElementById('toggle-map').addEventListener('click',()=>{flat=!flat;const target=controls.target.clone();camera.position.copy(target).add(flat?new THREE.Vector3(0,1800,5):new THREE.Vector3(1100,950,1250));controls.update()});
  document.getElementById('reset-map').addEventListener('click',()=>{flat=false;camera.position.copy(controls.target).add(new THREE.Vector3(1100,950,1250));controls.update()});
  new ResizeObserver(()=>{camera.aspect=host.clientWidth/host.clientHeight;camera.updateProjectionMatrix();renderer.setSize(host.clientWidth,host.clientHeight)}).observe(host);
  renderer.setAnimationLoop(()=>{controls.update();renderer.render(scene,camera)});
 } catch(error) {host.textContent='此电脑未能启用三维图形，请使用下方简化视图；档案功能不受影响。';}
}
