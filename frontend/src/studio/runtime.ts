export const standalone = import.meta.env.VITE_STUDIO_STANDALONE === '1';
export const managed = import.meta.env.VITE_STUDIO_WEB === '1';
export const studioOnly = standalone || managed;
