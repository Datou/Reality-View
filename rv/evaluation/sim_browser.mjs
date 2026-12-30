import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const src=process.env.RV_SIM
  ? pathToFileURL(resolve(process.env.RV_SIM,'node_modules/playwright/index.mjs'))
  : new URL('../../simulator/node_modules/playwright/index.mjs',import.meta.url);
export const {chromium}=await import(src.href);
