package org.genie.util;

import java.io.BufferedReader;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.commons.text.StringEscapeUtils;

public class Utils {
    public static String escapeString(String str) {
        return StringEscapeUtils.escapeJava(str);
    }

    public static boolean isValidVariableName(String name) {
        String pattern = "^[a-zA-Z_$][a-zA-Z0-9_$]*$";
        Pattern r = Pattern.compile(pattern);
        Matcher m = r.matcher(name);
        return m.matches();
    }

    public static String rename(String input) {
        if (input.startsWith("this.")) {
            input = input.substring(5);
        }
        if (input.startsWith("super.")) {
            input = input.substring(6);
        }
        return input.replace("*", "time").replace("+", "plus").replace("-", "minus").replace("/", "divide")
                .replace("=", "equal").replace("!", "not").replace(">", "greater").replace("<", "less")
                .replace("&", "and").replace("|", "or").replace("^", "xor").replace("%", "mod").replace("?", "question")
                .replace("(", "_").replace(")", "_").replace(" ", "").replace("[", "__").replace("]", "")
                .replace("\"", "_")
                .replace(".", "__").replace(",", "_").replace("'", "_");
    }

    public static String getOutput(String outputPath) throws IOException {
        // read output file
        return java.nio.file.Files.lines(java.nio.file.Paths.get(outputPath))
                .collect(java.util.stream.Collectors.joining("\n"));
    }

    public static void prepareProject(String projectDir, String sha) {
        // checkout the project at the given sha with bash command
        try {
            ProcessBuilder builder = new ProcessBuilder();
            builder.command("bash", "-c", "git checkout " + sha + " && " + "git clean -xfd");
            builder.directory(new File(projectDir)); // Optional: Set your working directory

            Process process = builder.start();

            BufferedReader reader = new BufferedReader(new InputStreamReader(process.getInputStream()));

            String line;
            while ((line = reader.readLine()) != null) {
                System.out.println(line);
            }

            int exitValue = process.waitFor();
            System.out.println("Exit value: " + exitValue);
        } catch (IOException | InterruptedException e) {
            e.printStackTrace();
        }
    }
}
