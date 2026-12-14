// Draws guide.glb and moves its face. All timing maths lives in jarvis/avatar.py; this file only applies numbers.
import * as THREE from "three";
import { GLTFLoader } from "./vendor/loaders/GLTFLoader.js";

const msg = document.getElementById("msg");
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
document.body.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.add(new THREE.AmbientLight(0xffffff, 1.4));
const light = new THREE.DirectionalLight(0xffffff, 1.2);
light.position.set(1, 2, 3);
scene.add(light);
const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 100);

function resize() {
  renderer.setSize(innerWidth, innerHeight);
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
}
addEventListener("resize", resize);
resize();

// ARKit blendshape names, the same ones the HoloLab guide uses
const state = { mouth: 0, blink: 0 };
const morphMeshes = [];

function frameFace(root) {
  // Aim at the meshes that have face blendshapes (the head), not the whole body
  const box = new THREE.Box3();
  if (morphMeshes.length) morphMeshes.forEach((m) => box.expandByObject(m));
  else box.setFromObject(root);
  const size = box.getSize(new THREE.Vector3());
  const centre = box.getCenter(new THREE.Vector3());
  const dist = (Math.max(size.y, size.x) / 2 / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))) * 1.3;
  camera.position.set(centre.x, centre.y, centre.z + Math.max(dist, 0.1));
  camera.lookAt(centre);
}

new GLTFLoader().load("./guide.glb", (gltf) => {
  gltf.scene.traverse((o) => {
    if (o.morphTargetDictionary && o.morphTargetInfluences) morphMeshes.push(o);
  });
  scene.add(gltf.scene);
  frameFace(gltf.scene);
  msg.textContent = morphMeshes.length ? "" : "model loaded, but it has no face blendshapes (mouth will not move)";
}, undefined, (err) => { msg.textContent = "could not load guide.glb: " + err; });

function setMorph(name, value) {
  for (const m of morphMeshes) {
    const i = m.morphTargetDictionary[name];
    if (i !== undefined) m.morphTargetInfluences[i] = value;
  }
}

async function poll() {
  try {
    Object.assign(state, await (await fetch("/state", { cache: "no-store" })).json());
  } catch { /* Jarvis closed: keep the last face */ }
  setTimeout(poll, 33);
}
poll();

function frame() {
  setMorph("jawOpen", state.mouth);
  setMorph("mouthOpen", state.mouth);
  setMorph("viseme_aa", state.mouth * 0.8);
  setMorph("eyeBlinkLeft", state.blink);
  setMorph("eyeBlinkRight", state.blink);
  renderer.render(scene, camera);
  requestAnimationFrame(frame);
}
frame();
