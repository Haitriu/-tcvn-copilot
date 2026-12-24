declare module "occt-import-js" {
  type Mesh = {
    name: string; color?: [number, number, number]; index: { array: number[] };
    attributes: { position: { array: number[] }; normal?: { array: number[] } };
  };
  type Reader = { ReadStepFile(content: Uint8Array, params: { linearUnit: "millimeter" | "meter" } | null): { success: boolean; meshes: Mesh[] } };
  export default function occt(options: { locateFile: (path: string) => string }): Promise<Reader>;
}
