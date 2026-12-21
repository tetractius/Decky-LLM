/**
 * `TextFieldProps` in @decky/ui extends React's `HTMLAttributes<HTMLInputElement>`,
 * which does not carry `placeholder` -- that lives on `InputHTMLAttributes`.
 * The underlying component is Steam's own, found by duck-typing out of
 * `CommonUIModule`, and it forwards unrecognised props to the rendered input,
 * so `placeholder` works at runtime despite not being declared.
 *
 * Augment the declaring module rather than dropping the prop, so the hint text
 * survives. Revisit if @decky/ui widens the interface upstream.
 */
declare module "@decky/ui/dist/components/TextField" {
  interface TextFieldProps {
    placeholder?: string;
  }
}

export {};
