// Browser APIs jsdom does not implement but the dashboard (charts, scrolling, downloads) touches.
import { vi } from "vitest";

globalThis.IS_REACT_ACT_ENVIRONMENT = false;
class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
globalThis.ResizeObserver = globalThis.ResizeObserver || ResizeObserverStub;
window.matchMedia = window.matchMedia || ((query) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }));
window.scrollTo = vi.fn();
Element.prototype.scrollIntoView = Element.prototype.scrollIntoView || vi.fn();
URL.createObjectURL = URL.createObjectURL || vi.fn(() => "blob:test");
URL.revokeObjectURL = URL.revokeObjectURL || vi.fn();
window.alert = vi.fn();
