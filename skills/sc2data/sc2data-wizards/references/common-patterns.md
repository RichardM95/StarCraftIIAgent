# SC2 Data Editor – Wizards

## Common Patterns

- **Embedded Wizards**: Use `type="Wizard:OtherWizardId"` for sub-dialogs.
- **Arrays**: Use `<count>` and `^VALUEINDEX^` for multiple fields.
- **Loading Existing**: Use `loadvalue` and `^LOADID^` for editing.
- **Macros for Reuse**: Factor common IDs or calculations.

Check generated catalog XML with local schemas. Use the Data Editor when wizard execution needs verification.
