package io.gavio.prompts;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

/** Built-in output or Tool Runtime trajectory assertion. */
public record EvalAssertion(String type, Object value, boolean caseSensitive) {

    public static EvalAssertion fromMap(Map<String, Object> data) {
        return new EvalAssertion(
                String.valueOf(data.get("type")),
                data.get("value"),
                Boolean.TRUE.equals(data.get("caseSensitive")));
    }

    public EvalAssertionResult check(String output) {
        return check(output, null);
    }

    public EvalAssertionResult check(String output, Map<String, Object> toolRuntimeRecord) {
        if (type.equals("required_tools")
                || type.equals("forbidden_tools")
                || type.equals("ordered_tools")) {
            List<String> expectedTools = expectedTools(value, type);
            List<String> names = toolRuntimeNames(toolRuntimeRecord);
            boolean passed = false;
            if (names != null) {
                if (type.equals("required_tools")) {
                    passed = names.containsAll(expectedTools);
                } else if (type.equals("forbidden_tools")) {
                    passed = expectedTools.stream().noneMatch(names::contains);
                } else {
                    int nextExpected = 0;
                    for (String name : names) {
                        if (nextExpected < expectedTools.size()
                                && name.equals(expectedTools.get(nextExpected))) {
                            nextExpected++;
                        }
                    }
                    passed = nextExpected == expectedTools.size();
                }
            }
            String reason = names == null
                    ? type + " assertion requires a valid Tool Runtime replay record"
                    : passed ? "passed" : type + " assertion failed";
            return new EvalAssertionResult(type, passed, value, reason);
        }
        if (type.equals("max_steps")) {
            if (!(value instanceof Number number)
                    || !Double.isFinite(number.doubleValue())
                    || number.doubleValue() < 0
                    || number.doubleValue() != Math.rint(number.doubleValue())) {
                throw new IllegalArgumentException("max_steps assertion value must be a nonnegative integer");
            }
            List<String> names = toolRuntimeNames(toolRuntimeRecord);
            boolean passed = names != null && names.size() <= number.longValue();
            String reason = names == null
                    ? "max_steps assertion requires a valid Tool Runtime replay record"
                    : passed ? "passed" : "max_steps assertion failed";
            return new EvalAssertionResult(type, passed, value, reason);
        }
        String expected = String.valueOf(value);
        boolean passed;
        switch (type) {
            case "regex" -> passed = Pattern.compile(expected).matcher(output).find();
            case "equals" -> passed = cmp(output, expected, caseSensitive);
            case "not_contains" -> passed = !haystack(output, caseSensitive).contains(needle(expected, caseSensitive));
            case "contains" -> passed = haystack(output, caseSensitive).contains(needle(expected, caseSensitive));
            default -> throw new IllegalArgumentException("unsupported eval assertion type: " + type);
        }
        return new EvalAssertionResult(type, passed, value, passed ? "passed" : type + " assertion failed");
    }

    private static List<String> expectedTools(Object value, String assertionType) {
        if (!(value instanceof List<?> rawTools)) {
            throw new IllegalArgumentException(
                    assertionType + " assertion value must be a list of tool names");
        }
        List<String> tools = new ArrayList<>();
        for (Object rawTool : rawTools) {
            if (!(rawTool instanceof String tool) || tool.isEmpty()) {
                throw new IllegalArgumentException(
                        assertionType + " assertion value must be a list of tool names");
            }
            tools.add(tool);
        }
        return tools;
    }

    private static List<String> toolRuntimeNames(Map<String, Object> record) {
        if (record == null || !(record.get("records") instanceof List<?> calls)) return null;
        List<String> names = new ArrayList<>();
        for (Object rawCall : calls) {
            if (!(rawCall instanceof Map<?, ?> call)
                    || !(call.get("name") instanceof String name)
                    || name.isEmpty()) {
                return null;
            }
            names.add(name);
        }
        return names;
    }

    private static boolean cmp(String left, String right, boolean caseSensitive) {
        return caseSensitive ? left.equals(right) : left.equalsIgnoreCase(right);
    }

    private static String haystack(String value, boolean caseSensitive) {
        return caseSensitive ? value : value.toLowerCase(Locale.ROOT);
    }

    private static String needle(String value, boolean caseSensitive) {
        return caseSensitive ? value : value.toLowerCase(Locale.ROOT);
    }
}
