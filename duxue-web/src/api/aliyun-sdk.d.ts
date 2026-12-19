// Pin the ESM entry point so server tracing never follows the SDK's UMD main.
declare module 'aliyun-auikit-aicall/dist/index.es.js' {
  export { default, AICallAgentType } from 'aliyun-auikit-aicall';
}
