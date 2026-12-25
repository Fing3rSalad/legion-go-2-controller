import deckyPlugin from "@decky/rollup";
import css from "rollup-plugin-css-only";

export default deckyPlugin({
  plugins: [
    css({ output: true })
  ]
});
