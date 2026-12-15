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

// Built-in head: no model file needed. Eyes and mouth are plain shapes we scale ourselves.
const parts = {};
function buildHead() {
  const skin = new THREE.MeshStandardMaterial({ color: 0x3fb8d8, roughness: 0.55, metalness: 0.1 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x06202b, roughness: 0.8 });
  const white = new THREE.MeshStandardMaterial({ color: 0xf2fbff, roughness: 0.4 });
  const head = new THREE.Group();
  const skull = new THREE.Mesh(new THREE.SphereGeometry(1, 48, 32), skin);
  skull.scale.set(0.9, 1.05, 0.95);
  head.add(skull);
  for (const side of [-1, 1]) {
    const eye = new THREE.Group();
    eye.position.set(side * 0.34, 0.2, 0.82);
    eye.add(new THREE.Mesh(new THREE.SphereGeometry(0.15, 24, 16), white));
    const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.075, 16, 12), dark);
    pupil.position.z = 0.11;
    eye.add(pupil);
    head.add(eye);
    (parts.eyes ||= []).push(eye);
  }
  const mouth = new THREE.Mesh(new THREE.SphereGeometry(0.2, 24, 16), dark);
  mouth.position.set(0, -0.42, 0.84);
  mouth.scale.set(1, 0.1, 0.3);
  head.add(mouth);
  parts.mouth = mouth;
  scene.add(head);
  camera.position.set(0, 0, 4.2);
  camera.lookAt(0, 0, 0);
  parts.head = head;
}

function useGlb() {
  new GLTFLoader().load("./guide.glb", (gltf) => {
    gltf.scene.traverse((o) => {
      if (o.morphTargetDictionary && o.morphTargetInfluences) morphMeshes.push(o);
    });
    scene.add(gltf.scene);
    frameFace(gltf.scene);
    msg.textContent = morphMeshes.length ? "" : "model loaded, but it has no face blendshapes (mouth will not move)";
  }, undefined, (err) => { msg.textContent = "could not load guide.glb, showing the built-in head: " + err; buildHead(); });
}

// Ask Jarvis which face to draw: the real model if it found guide.glb, else the built-in head
fetch("/info", { cache: "no-store" }).then((r) => r.json()).then((info) => {
  if (info.model === "glb") useGlb();
  else { buildHead(); msg.textContent = ""; }
}).catch(buildHead);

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
  if (parts.mouth) {  // built-in head: mouth opens taller, eyelids squash the eyes shut
    parts.mouth.scale.y = 0.1 + state.mouth * 0.9;
    for (const eye of parts.eyes) eye.scale.y = Math.max(0.08, 1 - state.blink);
    parts.head.rotation.y = Math.sin(performance.now() / 2500) * 0.12;  // a slight sway so it feels alive
  }
  setMorph("jawOpen", state.mouth);
  setMorph("mouthOpen", state.mouth);
  setMorph("viseme_aa", state.mouth * 0.8);
  setMorph("eyeBlinkLeft", state.blink);
  setMorph("eyeBlinkRight", state.blink);
  renderer.render(scene, camera);
  requestAnimationFrame(frame);
}
frame();
