import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

// jsdom lacks these browser APIs used by Radix UI and Recharts
class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
(globalThis as any).ResizeObserver = RO;
if (!window.matchMedia) {
  window.matchMedia = (q: string) =>
    ({ matches: false, media: q, onchange: null, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false }) as unknown as MediaQueryList;
}
Element.prototype.scrollIntoView = Element.prototype.scrollIntoView || function () {};
Element.prototype.hasPointerCapture = Element.prototype.hasPointerCapture || (() => false);
Element.prototype.releasePointerCapture = Element.prototype.releasePointerCapture || function () {};
window.URL.createObjectURL = window.URL.createObjectURL || (() => "blob:mock");

// mapbox-gl needs WebGL, which jsdom does not provide: replace it with a recording stub
vi.mock("mapbox-gl", () => {
  class FakeMap {
    handlers: Record<string, ((e?: unknown) => void)[]> = {};
    sources: Record<string, { setData: (d: unknown) => void; data?: unknown }> = {};
    layers: Record<string, { visibility: string }> = {};
    constructor() {
      setTimeout(() => (this.handlers["load"] ?? []).forEach((h) => h()), 0);
    }
    on(ev: string, a: unknown, b?: unknown) {
      const h = (typeof a === "function" ? a : b) as (e?: unknown) => void;
      (this.handlers[ev] ??= []).push(h);
      return this;
    }
    off() { return this; }
    once() { return this; }
    addControl() { return this; }
    addSource(id: string, s: { data?: unknown }) {
      this.sources[id] = { data: s.data, setData: (d) => (this.sources[id].data = d) };
    }
    getSource(id: string) { return this.sources[id]; }
    addLayer(l: { id: string }) { this.layers[l.id] = { visibility: "visible" }; }
    getLayer(id: string) { return this.layers[id]; }
    removeLayer(id: string) { delete this.layers[id]; }
    removeSource(id: string) { delete this.sources[id]; }
    setLayoutProperty(id: string, _k: string, v: string) { if (this.layers[id]) this.layers[id].visibility = v; }
    setPaintProperty() {}
    setFilter() {}
    setFeatureState() {}
    removeFeatureState() {}
    getCanvas() { return { style: {} }; }
    fitBounds() {}
    flyTo() {}
    isStyleLoaded() { return true; }
    queryRenderedFeatures() { return []; }
    resize() {}
    remove() {}
  }
  class Popup {
    setLngLat() { return this; }
    setHTML() { return this; }
    addTo() { return this; }
    remove() { return this; }
  }
  class Ctl {}
  const mod = { Map: FakeMap, Popup, NavigationControl: Ctl, ScaleControl: Ctl, accessToken: "" };
  return { default: mod, ...mod };
});
vi.mock("@mapbox/mapbox-gl-draw", () => ({
  default: class {
    getAll() { return { type: "FeatureCollection", features: [] }; }
    delete() {}
    deleteAll() {}
    changeMode() {}
    onAdd() { return document.createElement("div"); }
    onRemove() {}
  },
}));
vi.mock("mapbox-gl/dist/mapbox-gl.css", () => ({}));
vi.mock("@mapbox/mapbox-gl-draw/dist/mapbox-gl-draw.css", () => ({}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
