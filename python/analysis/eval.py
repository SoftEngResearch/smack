import collections
import glob
from typing import List, Set
from macros import Macros
import seutil as se
from util import Util
import os
from jsonargparse import CLI
import logging
import re
import time
import subprocess
from tqdm import tqdm
import traceback
from seutil import latex
from analysis.reduce import reduce_suite

logger = se.log.get_logger(__name__)


class EvalExtracted:
    # python -m analysis.eval batch_parse_log --test_type "r0" --stmt_type "covered" --tool Macros.randoop
    def batch_parse_log(
        self, test_type: str, stmt_type: str, tool: str, project: str = None
    ):
        """Parse the inline tests.

        Args:
            test_type (str): The type of the test.
            stmt_type (str): The type of the statement.
            tool (str): The tool used to generate the tests.
            project (str, optional): The project name. Run only one project. Defaults to None.
        """
        e2e_log_path = (
            Macros.log_dir / "parse-log" / f"{test_type}-{stmt_type}-{tool}.log"
        )
        # File to store the time
        e2e_time_path = (
            Macros.results_dir / "time" / f"run-its-{test_type}-{stmt_type}-{tool}.json"
        )
        if e2e_time_path.exists():
            e2e_time = se.io.load(e2e_time_path, se.io.Fmt.jsonPretty)
        else:
            e2e_time = dict()
        # Clear the log file
        se.io.dump(e2e_log_path, [], se.io.Fmt.txtList)

        for project_name, sha in Util.get_project_names_list_with_sha():
            if project is not None and project_name != project:
                continue
            # Check if inline_test_log_path exists
            inline_test_log_path = (
                Macros.generated_tests_dir
                / project_name
                / f"{test_type}-{stmt_type}-{tool}-inlinetests.txt"
            )
            if not inline_test_log_path.exists():
                print(f"no inline test log {inline_test_log_path}")
                continue
            Util.prepare_project(project_name, sha)
            # Dir that stores generated java files with inline tests
            proj_generated_tests_dir = f"{Macros.generated_tests_dir}/{project_name}/{test_type}-{stmt_type}-{tool}"

            start_time = time.time()
            se.io.mkdir(proj_generated_tests_dir, fresh=True)
            # Add inline tests back to the source code
            self.parse_log(
                project_name,
                sha,
                inline_test_log_path,
                proj_generated_tests_dir,
                e2e_log_path,
            )
            end_time = time.time()
            e2e_time[f"{project_name}_parse_log"] = end_time - start_time
        se.io.dump(e2e_time_path, e2e_time, se.io.Fmt.jsonPretty)

    def batch_run_inline_tests(
        self, test_type: str, stmt_type: str, tool: str, project: str = None
    ):
        """Run the inline tests.

        Args:
            test_type (str): The type of the test.
            stmt_type (str): The type of the statement.
            tool (str): The tool used to generate the tests.
            project (str, optional): The project name. Run only one project. Defaults to None.
        """
        e2e_log_path = (
            Macros.log_dir / "run-inline-tests" / f"{test_type}-{stmt_type}-{tool}.log"
        )
        # File to store the time
        e2e_time_path = Macros.time_dir / f"run-its-{test_type}-{stmt_type}-{tool}.json"
        if e2e_time_path.exists():
            e2e_time = se.io.load(e2e_time_path, se.io.Fmt.jsonPretty)
        else:
            e2e_time = dict()
        # Clear the log file
        se.io.dump(e2e_log_path, [], se.io.Fmt.txtList)

        for project_name, sha in Util.get_project_names_list_with_sha():
            if project is not None and project_name != project:
                continue
            # Dir that stores generated java files with inline tests
            proj_generated_tests_dir = f"{Macros.generated_tests_dir}/{project_name}/{test_type}-{stmt_type}-{tool}"
            # Compile and run inline tests
            inline_tests_dir = (
                Macros.inline_tests_dir
                / f"{test_type}-{stmt_type}-{tool}"
                / project_name
            )
            # Remove the files in the inline tests dir
            se.bash.run(f"rm -rf {inline_tests_dir}/*")

            inlinetest_reports_dir = (
                Macros.inline_tests_report_dir / f"{test_type}-{stmt_type}-{tool}"
            )
            se.bash.run(f"rm {inlinetest_reports_dir}/{project_name}.json")
            se.bash.run(
                f"rm {inlinetest_reports_dir}/{project_name}-comp-failed-tests.txt"
            )
            se.bash.run(f"mkdir -p {inlinetest_reports_dir}")
            cached_objects_dir = (
                Macros.generated_tests_dir
                / project_name
                / f".inlinegen-{stmt_type}-stmts-{tool}-tests"
            )

            start_time = time.time()
            self.run_inline_tests(
                project_name,
                sha,
                proj_generated_tests_dir,
                inline_tests_dir,
                inlinetest_reports_dir,
                cached_objects_dir,
            )
            end_time = time.time()
            e2e_time[f"{project_name}_run_its"] = end_time - start_time
        se.io.dump(e2e_time_path, e2e_time, se.io.Fmt.jsonPretty)

    # python -m analysis.eval analyze_inline_tests_reports
    def analyze_inline_tests_reports(self, test_type: str, stmt_type: str, tool: str):
        """Generate a txt file that contains a list of failed tests and a list of passed tests.

        Args:
            inline_test_type (str): r0 or r1
            stmt_type (str): covered or uncovered
            tool (str): randoop or evosuite
        """
        test_report_dir = (
            Macros.inline_tests_report_dir / f"{test_type}-{stmt_type}-{tool}"
        )
        # iterate all reports in the report directory
        failed_test_file_path = f"{Macros.tests_pass_fail_dir}/{test_type}-{stmt_type}-{tool}-failed-tests.txt"
        passed_test_file_path = f"{Macros.tests_pass_fail_dir}/{test_type}-{stmt_type}-{tool}-passed-tests.txt"
        self.analyze_inline_tests_reports_helper(
            test_report_dir, failed_test_file_path, passed_test_file_path
        )

    def analyze_inline_tests_reports_helper(
        self,
        test_report_dir: str,
        failed_test_file_path: str,
        passed_test_file_path: str,
    ):
        if os.path.exists(failed_test_file_path):
            failed_tests = set(se.io.load(failed_test_file_path, se.io.Fmt.txtList))
        else:
            failed_tests = set()
        passed_tests = set()
        for report_file in os.listdir(test_report_dir):
            if not report_file.endswith(".json"):
                continue
            project_name = report_file.replace(".json", "")
            report = se.io.load(f"{test_report_dir}/{report_file}", se.io.Fmt.json)
            if not report or "compilation failure" in report:
                continue
            # number_of_tests = report["testsuite"]["@tests"]
            # number_of_errors = report["testsuite"]["@errors"]
            # number_of_failures = report["testsuite"]["@failures"]
            # failed tests detail
            if "testcase" not in report["testsuite"]:
                continue
            test_cases = report["testsuite"]["testcase"]
            if not isinstance(test_cases, list):
                test_cases = [test_cases]
            for test_case in test_cases:
                target_stmt_linenumber = (
                    test_case["@classname"]
                    .split(".")[-1]
                    .split("_")[-1]
                    .replace("Test", "")
                )
                class_name = test_case["@classname"].replace(
                    f"_{target_stmt_linenumber}Test", ""
                )
                inline_test_linenumber = (
                    test_case["@name"].replace("testLine", "").replace("()", "")
                )
                if "failure" in test_case or "error" in test_case:
                    # collect the failed test
                    failed_tests.add(
                        f"{project_name};{class_name};{target_stmt_linenumber};{inline_test_linenumber}"
                    )
                else:
                    passed_tests.add(
                        f"{project_name};{class_name};{target_stmt_linenumber};{inline_test_linenumber}"
                    )

        se.io.dump(
            failed_test_file_path,
            sorted(list(failed_tests)),
            se.io.Fmt.txtList,
        )
        se.io.dump(
            passed_test_file_path,
            sorted(list(passed_tests)),
            se.io.Fmt.txtList,
        )

    # python -m analysis.eval copy_source_code
    def copy_source_code(self):
        """Copy the generated inline tests before removing failing tests"""
        for project_name in Util.get_project_names_list():
            for test_type in [Macros.r0, Macros.r1]:
                for stmt_type in [Macros.covered, Macros.uncovered]:
                    for tool in [Macros.randoop, Macros.evosuite]:
                        source_dir = (
                            Macros.generated_tests_dir
                            / project_name
                            / f"{test_type}-{stmt_type}-{tool}"
                        )
                        all_source_dir = (
                            Macros.generated_tests_dir
                            / project_name
                            / f"{test_type}-{stmt_type}-{tool}-all"
                        )
                        if all_source_dir.exists():
                            se.bash.run(f"rm -rf {all_source_dir}")

                        if source_dir.exists():
                            se.bash.run(f"cp -r {source_dir} {all_source_dir}")

    # python -m analysis.eval remove_failed_inline_tests
    def remove_failed_inline_tests(self):
        """Remove the failed inline tests from the source code.
        Source code with inline tests are stored in the Macros.generated_tests_dir / project_name / f"{test_type}-{stmt_type}-{tool}"
        """
        for test_type in [Macros.r0, Macros.r1]:
            for stmt_type in [Macros.covered, Macros.uncovered]:
                for tool in [Macros.randoop, Macros.evosuite]:
                    failed_test_file_path = f"{Macros.tests_pass_fail_dir}/{test_type}-{stmt_type}-{tool}-failed-tests.txt"
                    if not os.path.exists(failed_test_file_path):
                        continue
                    failed_tests = se.io.load(failed_test_file_path, se.io.Fmt.txtList)

                    removed_failed_tests = []
                    removed_failed_tests_path = (
                        Macros.log_dir
                        / "remove-failed-tests"
                        / f"{test_type}-{stmt_type}-{tool}.json"
                    )

                    num_of_failed_tests = 0
                    project_to_failed_tests_to_line_nums = collections.defaultdict(
                        lambda: collections.defaultdict(list)
                    )
                    for failed_test in failed_tests:
                        project_name = failed_test.split(";")[0]
                        full_class_with_line_num = ";".join(failed_test.split(";")[1:3])
                        it_line_num = failed_test.split(";")[-1]
                        project_to_failed_tests_to_line_nums[project_name][
                            full_class_with_line_num
                        ].append(it_line_num)
                    for (
                        project_name,
                        failed_tests,
                    ) in project_to_failed_tests_to_line_nums.items():
                        for full_class_with_line_num, line_nums in failed_tests.items():
                            full_class_name = full_class_with_line_num.split(";")[0]
                            target_line_num = full_class_with_line_num.split(";")[1]
                            file_path_with_inline_test = (
                                Macros.generated_tests_dir
                                / project_name
                                / f"{test_type}-{stmt_type}-{tool}"
                                / (
                                    full_class_name.split(r"$")[0].replace(".", "/")
                                    + ".java"
                                )
                            )
                            if not os.path.exists(file_path_with_inline_test):
                                print(
                                    f"no inline test file {file_path_with_inline_test}"
                                )
                                continue
                            file_content = se.io.load(
                                file_path_with_inline_test, se.io.Fmt.txtList
                            )
                            for line_num in line_nums:
                                failed_test = {
                                    "project": project_name,
                                    "file_path": f"{file_path_with_inline_test}",
                                    "full_class": full_class_name,
                                    "target_line_number": target_line_num,
                                    "it_line_number": line_num,
                                    "it": file_content[int(line_num) - 1],
                                }
                                removed_failed_tests.append(failed_test)
                                if file_content[int(line_num) - 1] != "":
                                    num_of_failed_tests += 1
                                file_content[int(line_num) - 1] = ""
                            # check if there are inline tests left
                            num_its = 0
                            for line in file_content:
                                if line.strip().startswith(Macros.ITEST_DECLARE + "("):
                                    num_its += 1
                            if num_its > 0:
                                se.io.dump(
                                    file_path_with_inline_test,
                                    file_content,
                                    se.io.Fmt.txtList,
                                )
                            else:
                                se.bash.run(f"rm {file_path_with_inline_test}")
                        # remove the directory if it does not contain any Java files
                        source_code_with_its_dir = (
                            Macros.generated_tests_dir
                            / project_name
                            / f"{test_type}-{stmt_type}-{tool}"
                        )
                        java_files = glob.glob(
                            f"{source_code_with_its_dir}/**/*.java", recursive=True
                        )
                        if len(java_files) == 0:
                            se.bash.run(f"rm -rf {source_code_with_its_dir}")
                    se.io.dump(
                        removed_failed_tests_path,
                        removed_failed_tests,
                        se.io.Fmt.jsonPretty,
                    )
                    print("num_of_failed_tests", num_of_failed_tests)

    def parse_log(
        self,
        project_name: str,
        commit: str,
        inline_test_log_path: str,
        proj_generated_tests_dir: str,
        log_path: str,
    ):
        # Parse log
        with se.io.cd(Macros.downloads_dir / project_name):
            # checkout to the original commit for inserting inline tests
            se.bash.run(f"git clean -xfd")
            se.bash.run(f"git checkout .")
            se.bash.run(f"git checkout {commit}")
        full_file_paths = Util.list_java_files(f"{Macros.downloads_dir}/{project_name}")
        # Rename "condExprRes" to "group()"
        temp_inline_test_log_path = f"{inline_test_log_path}.temp"
        log_content = se.io.load(inline_test_log_path, se.io.Fmt.txt)
        log_content = log_content.replace(
            "checkEq(condExprRes,true)", "checkTrue(group())"
        ).replace("checkEq(condExprRes,false)", "checkFalse(group())")
        if not log_content.startswith(Macros.downloads_dir_str):
            lines = []
            for line in log_content.split("\n"):
                tokens = line.split(";")
                local_path = (
                    Macros.downloads_dir_str
                    + "/"
                    + project_name
                    + tokens[0].split(project_name)[-1]
                )
                line = local_path + ";" + ";".join(tokens[1:])
                lines.append(line)
            log_content = "\n".join(lines)
        se.io.dump(temp_inline_test_log_path, log_content, se.io.Fmt.txt)
        try:
            with se.io.cd(Macros.java_raninline_dir):
                se.bash.run(
                    f'mvn exec:java -Dexec.mainClass="org.raninline.App" -Dexec.args="a {temp_inline_test_log_path}"',
                    0,
                )
        except Exception as e:
            se.io.dump(
                log_path,
                [f"Exception when adding inline tests back to the source code: {e}"],
                se.io.Fmt.txtList,
                append=True,
            )
        file_paths_with_inline_tests = Util.list_java_files_with_inline_tests(
            project_name, full_file_paths
        )
        for full_file_path in file_paths_with_inline_tests:
            # It is possible that one project has multiple files with the same name
            # create dir starts {Macros.downloads_dir}/{project_name} from to the generated tests dir
            # e.g., {Macros.downloads_dir}/{project_name}/src/main/java/com/google/gson/JsonParser.java
            # to {proj_generated_tests_dir}/com/google/gson/JsonParser.java
            file_path = full_file_path.replace(
                f"{Macros.downloads_dir}/{project_name}/src/main/java",
                f"{proj_generated_tests_dir}",
            )
            if project_name == "restfb_restfb" and "src/main/lombok" in full_file_path:
                file_path = full_file_path.replace(
                    f"{Macros.downloads_dir}/{project_name}/src/main/lombok",
                    f"{proj_generated_tests_dir}",
                )
            se.bash.run(f"mkdir -p {os.path.dirname(file_path)}")
            se.bash.run(f"cp {full_file_path} {file_path}")
        file_with_inline_tests = len(file_paths_with_inline_tests)
        se.io.dump(
            log_path,
            [f"{project_name} {commit} {file_with_inline_tests} files"],
            se.io.Fmt.txtList,
            append=True,
        )
        se.bash.run(f"rm {temp_inline_test_log_path}")

    def run_inline_tests(
        self,
        project_name: str,
        sha: str,
        generated_tests_dir: str,
        inline_tests_dir: str,
        inlinetest_reports_dir: str,
        cached_objects_dir: str,
        parse_inline_tests: bool = True,
        deps_file_path: str = None,
    ):
        if not os.path.exists(generated_tests_dir):
            print(f"no generated tests {generated_tests_dir} for {project_name}")
            return

        Util.prepare_project(project_name, sha)

        if not os.path.exists(inline_tests_dir) or parse_inline_tests:
            # parse inline tests
            self.parse_inline_tests(
                project_name,
                sha,
                generated_tests_dir,
                inline_tests_dir,
                None,
                deps_file_path,
            )

        # compile and run the generated JUnit tests
        run_res, returncode = Util.run_inline_tests(
            project_name,
            sha,
            inline_tests_dir,
            inlinetest_reports_dir,
            cached_objects_dir,
            None,
            deps_file_path,
        )
        if returncode != 0:
            print(f"inline test failed for {project_name} {sha}")
        if run_res:
            se.io.dump(
                f"{inlinetest_reports_dir}/{project_name}.json",
                run_res,
                se.io.Fmt.jsonPretty,
            )

    def parse_inline_tests(
        self,
        project_name: str,
        sha: str,
        generated_tests_dir: str,
        inlinetest_package_dir: str,
        file_path_with_inline_tests: str = None,
        dep_file_path: str = None,
    ):
        if file_path_with_inline_tests is not None:
            # if file path is provided, only parse the inline tests in that file
            file_paths_with_inline_tests = [file_path_with_inline_tests]
        else:
            # find all java files with inline tests
            file_paths_with_inline_tests = Util.list_java_files(generated_tests_dir)
            if len(file_paths_with_inline_tests) == 0:
                print(f"no inline tests found in {project_name}")
                return
        # copy the generated test cases to a package
        if os.path.exists(inlinetest_package_dir):
            se.bash.run(f"rm -rf {inlinetest_package_dir}")
        se.bash.run(f"mkdir -p {inlinetest_package_dir}")

        # temp dir to store the generated files
        temp_dir = Macros.log_dir / "temp-parse-its"
        if not temp_dir.exists():
            se.bash.run(f"mkdir -p {temp_dir}")

        # create a dep file
        if dep_file_path is None:
            dep_file_path = (
                Macros.generated_tests_dir / project_name / "randoop-deps.txt"
            )
        if not dep_file_path.exists():
            Util.dump_dependencies(project_name, sha, f"{dep_file_path}")

        # for each java file, parse the inline tests to JUnit tests
        for file_path in file_paths_with_inline_tests:
            se.bash.run(f"rm -rf {temp_dir}/*")
            # restfb has two packages, one is in src/main/java, the other is in src/main/lombok
            if project_name == "restfb_restfb":
                app_src_path = f"{Macros.downloads_dir}/{project_name}/src/main/java:{Macros.downloads_dir}/{project_name}/src/main/lombok:{Macros.downloads_dir}/{project_name}/src/test/java"
            else:
                app_src_path = f"{Macros.downloads_dir}/{project_name}/src/main/java:{Macros.downloads_dir}/{project_name}/src/test/java"
            command = f"java -cp {Macros.itest_jar} org.inlinetest.InlineTestRunnerSourceCode --input_file={file_path} --assertion_style=junit --output_dir={temp_dir} --multiple_test_classes=true --dep_file_path={dep_file_path} --app_src_path={app_src_path}"
            try:
                se.bash.run(command, 0, timeout=180)

                # move the generated inline tests to the package
                generated_files = glob.glob(
                    f"{temp_dir}" + "/**/*.java", recursive=True
                )
                for generated_file_path in generated_files:
                    content = se.io.load(generated_file_path, se.io.Fmt.txtList)
                    if len(content) == 0:
                        print(
                            f"no inline tests found in {generated_file_path} for {project_name}"
                        )
                        continue
                    package = content[0]
                    package = package.replace("package ", "")
                    package = package.replace(";", "")
                    package_to_dir = package.replace(".", "/")
                    # new file path
                    new_file_path = f"{inlinetest_package_dir}/{package_to_dir}/{generated_file_path.split('/')[-1]}"
                    se.io.dump(new_file_path, content, se.io.Fmt.txtList)

            except subprocess.TimeoutExpired as e:
                print(
                    f"timeout when parsing inline tests {file_path} for {project_name}"
                )
                continue
            except Exception as e:
                print(f"error when parsing inline tests {file_path} for {project_name}")
                continue

    # python -m analysis.eval batch_generate_mutants --mutator=universalmutator
    def batch_generate_mutants(self, mutator: str, project: str = None):
        """Generate mutants for all projects."""
        time_file_path = (
            Macros.results_dir / "time" / f"generate-mutants-{mutator}.json"
        )
        if time_file_path.exists():
            time_dict = se.io.load(time_file_path, se.io.Fmt.json)
        else:
            time_dict = {}

        for project_name, sha in Util.get_project_names_list_with_sha():
            if project is not None and project_name != project:
                continue
            output_path = Macros.mutants_dir / f"{project_name}-{sha}-{mutator}.json"
            start_time = time.time()
            self.generate_mutants(
                project_name, sha, mutator, Macros.uncovered, output_path
            )
            end_time = time.time()
            time_dict[project_name] = end_time - start_time
        se.io.dump(time_file_path, time_dict, se.io.Fmt.jsonPretty)

    def generate_mutants(
        self,
        project_name: str,
        sha: str,
        mutator: str,
        stmt_type: str,
        output_path: str,
    ):
        results = []

        target_stmts_path = (
            Macros.exlidata_dir
            / "results"
            / "target-stmt"
            / f"{project_name}-{sha}.txt"
        )
        target_stmts = Util.get_target_stmts(
            target_stmts_path, stmt_type, True, project_name
        )

        Util.prepare_project(project_name, sha)

        # loop through lines in file:https://stackoverflow.com/questions/48124206/iterate-through-a-file-lines-in-python
        if mutator == Macros.universalmutator:
            for target_stmt in target_stmts:
                orig_path = target_stmt.split(";")[0]
                line_num = target_stmt.split(";")[1]
                line_results = self.generate_mutants_for_each_line(
                    project_name, orig_path, line_num
                )
                results.extend(line_results)
        elif mutator == Macros.major:
            file_to_line_nums = collections.defaultdict(set)
            for target_stmt in target_stmts:
                orig_path = target_stmt.split(";")[0]
                line_num = target_stmt.split(";")[1]
                file_to_line_nums[orig_path].add(line_num)
            for orig_path, line_nums in file_to_line_nums.items():
                line_results = self.generate_mutants_for_each_file(
                    project_name, sha, orig_path, line_nums
                )
                results.extend(line_results)

        # save results
        if results:
            # for each item in result, add index
            for i, item in enumerate(results):
                item["id"] = i
            se.io.dump(
                output_path,
                results,
                se.io.Fmt.jsonPretty,
            )

    def generate_mutants_for_each_line(
        self, project_name: str, orig_path: str, line_num: str
    ):
        results = []

        mutants_path = Macros.log_dir / f"{project_name}-mutants-temp"
        if not mutants_path.exists():
            se.bash.run(f"mkdir -p {mutants_path}")

        line_num_file_path = Macros.log_dir / f"{project_name}-templinenum.txt"
        se.io.dump(line_num_file_path, line_num, se.io.Fmt.txt)
        # Step 3: call UniversalMutator and append json to results (loop through created mutants)
        # https://www.geeksforgeeks.org/how-to-iterate-over-files-in-directory-using-python/

        with se.io.cd(Macros.downloads_dir / project_name):
            # clean the project
            se.bash.run(f"git clean -xfd", 0)
            se.bash.run(f"git checkout .", 0)

        se.bash.run(
            f"mutate {orig_path} --noCheck --mutantDir {mutants_path} --lines {line_num_file_path}",
            0,
        )
        # count number of lines in original file
        orig_line_num = self.file_len(orig_path)
        for filename in os.scandir(mutants_path):
            if filename.is_file():
                mutant_line_num = self.file_len(filename.path)
                # make json here (ignore mutants that insert or delete a line)
                if orig_line_num == mutant_line_num:
                    # check if the project can be compiled
                    compile_result = self.compile_mutated_code(
                        project_name, orig_path, filename.path, line_num
                    )
                    if compile_result:
                        results.append(compile_result)
        # clean
        se.bash.run(f"rm -rf {mutants_path}")
        se.bash.run(f"rm -rf {line_num_file_path}")
        return results

    # https://stackoverflow.com/questions/845058/how-to-get-line-count-of-a-large-file-cheaply-in-python
    def file_len(self, filename: str) -> int:
        with open(filename) as f:
            for i, _ in enumerate(f):
                pass
        return i + 1

    def get_line(self, filename: str, line_num: int) -> str:
        lines = se.io.load(filename, se.io.Fmt.txtList)
        return lines[line_num - 1]

    def compile_mutated_code(
        self, project_name: str, orig_path: str, mutated_file_path: str, line_num: str
    ):
        mutated_code = self.get_line(mutated_file_path, int(line_num))
        if mutated_code.strip().startswith(r"/*") and mutated_code.strip().endswith(
            r"*/"
        ):
            # ignore mutants that are comments
            return {}
        with se.io.cd(Macros.downloads_dir / project_name):
            # clean the project
            se.bash.run(f"git clean -xfd", 0)
            se.bash.run(f"git checkout .", 0)
            # get the original code
            original_code = self.get_line(orig_path, int(line_num))
            # copy the mutated file to the original file
            se.bash.run(f"cp {mutated_file_path} {orig_path}")
            try:
                se.bash.run(f"mvn compile", 0)
                # if the project can be compiled, save the mutant
                return {
                    "filepath": orig_path,
                    "linenumber": int(line_num),
                    "orginal_code": original_code,
                    "mutated_code": mutated_code,
                }
            except:
                # if the project cannot be compiled, ignore the mutant
                return {}

    def generate_mutants_for_each_file(
        self, project_name: str, sha: str, orig_path: str, line_nums: Set[str]
    ):
        results = []

        mutants_path = Macros.log_dir / f"{project_name}-mutants-temp"
        if not mutants_path.exists():
            se.bash.run(f"mkdir -p {mutants_path}")

        with se.io.cd(Macros.downloads_dir / project_name):
            # clean the project
            se.bash.run(f"git clean -xfd", 0)
            se.bash.run(f"git checkout .", 0)
            # compile the project with javac (required by Major)
            se.bash.run("mvn test-compile $SKIPS", 0)
            deps_path = f"{Macros.unit_tests_dir}/{project_name}-{sha}/deps.txt"
            se.bash.run(f"cp {deps_path} .", 0)

        with se.io.cd(mutants_path):
            cmd = f"{Macros.major_script} -cp $(< {Macros.downloads_dir}/{project_name}/randoop-deps.txt) --export export.mutants {orig_path}"
            print(cmd)
            se.bash.run(cmd, 0)
            mutants_log_path = mutants_path / "mutants.log"
            mutants_log = se.io.load(mutants_log_path, se.io.Fmt.txtList)
            line_number_to_mutant_ids = collections.defaultdict(set)
            for mutant in mutants_log:
                tokens = mutant.split(":")
                mutant_id = tokens[0]
                mutant_line_num = tokens[-2]
                if mutant_line_num in line_nums:
                    line_number_to_mutant_ids[mutant_line_num].add(mutant_id)
            mutants_dir = mutants_path / "mutants"
            for line_num, mutant_ids in line_number_to_mutant_ids.items():
                for mutant_id in mutant_ids:
                    # find the java file in mutants_dir / mutant_id
                    java_files = glob.glob(
                        f"{mutants_dir}/{mutant_id}/**/*.java", recursive=True
                    )
                    print(f"{mutants_dir}/{mutant_id}/**/*.java")
                    if len(java_files) != 1:
                        print(f"Error: {mutant_id} has {len(java_files)} java files")
                        continue
                    mutant_path = java_files[0]
                    compile_res = self.compile_mutated_code(
                        project_name, orig_path, mutant_path, line_num
                    )
                    if compile_res:
                        results.append(compile_res)
        # clean
        se.bash.run(f"rm -rf {mutants_path}")
        return results

    # python -m analysis.eval batch_run_tests_with_mutants --test_type "r0" --stmt_type "covered" --tool Macros.randoop --mutator "universalmutator"
    def batch_run_tests_with_mutants(
        self,
        test_type: str,
        stmt_type: str,
        tool: str,
        mutator: str,
        project: str = None,
    ):
        """Batch process all projects to run tests after applying each mutant to source, and check if tests can kill the mutant.

        Args:
            test_type (str): r0 or r1
            stmt_type (str): covered or uncovered
            tool (str): randoop or evosuite
            mutator (str): universalmutator or major
            project (str, optional): The project name. Run only one project. Defaults to None.
        """
        log_dir = Macros.log_dir / "mutate-inline-tests"
        e2e_log_path = log_dir / f"mutate-{test_type}-{tool}-{stmt_type}-{mutator}.log"
        # File to store the time
        e2e_time_path = (
            Macros.time_dir
            / f"mutate-run-its-{test_type}-{stmt_type}-{tool}-{mutator}.json"
        )
        if e2e_time_path.exists():
            e2e_time = se.io.load(e2e_time_path, se.io.Fmt.jsonPretty)
        else:
            e2e_time = dict()
        # Clear the log file
        se.io.dump(e2e_log_path, [], se.io.Fmt.txtList)

        for project_name, commit in Util.get_project_names_list_with_sha():
            if project is not None and project_name != project:
                continue

            start_time = time.time()
            self.mutate_and_run_inline_tests(
                test_type, stmt_type, tool, mutator, project_name, commit, log_dir
            )
            end_time = time.time()
            e2e_time[f"{project_name}_mutate_and_run_its"] = end_time - start_time
        se.io.dump(e2e_time_path, e2e_time, se.io.Fmt.jsonPretty)

    def mutate_and_run_inline_tests(
        self,
        test_type: str,
        stmt_type: str,
        tool: str,
        mutator: str,
        project_name: str,
        sha: str,
        log_dir: str,
    ):
        res_file_path = f"{Macros.mutants_eval_res_dir}/{test_type}-{stmt_type}-{tool}-{mutator}/{project_name}.json"
        run_inline_test_log_dir = f"{log_dir}/{test_type}-{stmt_type}-{tool}-{mutator}"
        se.bash.run(f"mkdir -p {run_inline_test_log_dir}")

        mutants = Util.get_mutants(project_name, sha, mutator, stmt_type)
        if not mutants:
            return

        temp_dir = Macros.log_dir / "eval" / "temp"
        if not temp_dir.exists():
            se.bash.run(f"mkdir -p {temp_dir}")

        res = []
        updated_mutants = []
        for mutant in tqdm(mutants):
            mutant_index = mutant["id"]
            if "compilation_failure" in mutant and mutant["compilation_failure"]:
                updated_mutants.append(mutant)
                continue

            # TODO: fix this typo: orginal_code -> original_code
            original_code = mutant["orginal_code"].strip()
            mutated_code = mutant["mutated_code"].strip()
            file_path = mutant["filepath"]
            line_num = mutant["linenumber"]
            # Check if the inline test passes
            passed_tests_file = f"{Macros.tests_pass_fail_dir}/{test_type}-{stmt_type}-{tool}-passed-tests.txt"
            can_pass = Util.inline_test_passes(
                passed_tests_file,
                project_name,
                file_path,
                line_num,
            )
            if can_pass == False:
                updated_mutants.append(mutant)
                continue
            inline_test_name = (
                file_path.split("/")[-1].split(".")[0] + f"_{line_num}Test.java"
            )
            mutant_res = {}
            mutant_res["id"] = mutant_index
            # add inline tests to the file
            Util.prepare_project(project_name, sha)
            with se.io.cd(Macros.downloads_dir / project_name):
                inline_test_fqn = Util.get_full_class_name(file_path)
                inline_test_path_with_package = (
                    inline_test_fqn.replace(".", "/") + ".java"
                )
                file_path_with_inline_test = (
                    Macros.generated_tests_dir
                    / project_name
                    / f"{test_type}-{stmt_type}-{tool}"
                    / inline_test_path_with_package
                )
                if not file_path_with_inline_test.exists():
                    print(f"no inline test for {file_path_with_inline_test}")
                    updated_mutants.append(mutant)
                    continue

                file_path_with_inline_test_temp = (
                    temp_dir / inline_test_path_with_package
                )
                # create temp file's parent dir
                se.bash.run(
                    f"mkdir -p {os.path.dirname(file_path_with_inline_test_temp)}"
                )
                se.bash.run(
                    f"cp {file_path_with_inline_test} {file_path_with_inline_test_temp}"
                )

                try:
                    Util.apply_mutant(
                        original_code, mutated_code, file_path_with_inline_test_temp
                    )
                except Exception as e:
                    mutant["compilation_failure"] = True
                    mutant["exception"] = Util.collect_exception_from_stacktrace(
                        traceback.format_exc()
                    )
                    updated_mutants.append(mutant)
                    continue

                # parse inline tests
                inlinetest_package_dir = (
                    Macros.mutated_inline_tests_dir
                    / f"{test_type}-{stmt_type}-{tool}-{mutator}"
                    / f"{project_name}"
                )
                if not inlinetest_package_dir.exists():
                    se.bash.run(f"mkdir -p {inlinetest_package_dir}")

                dep_file_path = (
                    Macros.generated_tests_dir / project_name / "randoop-deps.txt"
                )
                if not dep_file_path.exists():
                    Util.dump_dependencies(project_name, sha, f"{dep_file_path}")

                parse_suc, exception = Util.parse_inline_test(
                    project_name,
                    sha,
                    f"{file_path_with_inline_test_temp}",
                    line_num,
                    inlinetest_package_dir,
                    dep_file_path,
                    load_xml=True,
                )
                if not parse_suc:
                    mutant_res[f"killed"] = False
                    mutant_res[f"time"] = 0
                    mutant_res["exception"] = exception
                    updated_mutants.append(mutant)
                    res.append(mutant_res)
                    continue

                # clean the temp dir
                se.bash.run(f"rm -rf {temp_dir}/*")

                inline_test_name = (
                    file_path.split("/")[-1].split(".")[0] + f"_{line_num}Test.java"
                )
                # mutant_index is unique for each mutant, although inline_test_name may not be unique, mutation_log_file is unique
                mutation_log_file = f"{run_inline_test_log_dir}/{project_name}-{inline_test_name.replace('.java', '')}-{mutant_index}.log"
                if os.path.exists(mutation_log_file):
                    # remove the log file if it exists
                    se.bash.run(f"rm {mutation_log_file}")
                try:
                    # add timeout when running tests
                    with se.TimeUtils.time_limit(600):
                        start_time = time.time()
                        # run inline test
                        inline_test_file_path = (
                            inlinetest_package_dir / inline_test_name
                        )
                        # copy the cached objects to the inline test dir
                        cached_objects_dir = (
                            Macros.generated_tests_dir
                            / project_name
                            / f".inlinegen-{stmt_type}-stmts-{tool}-tests"
                        )
                        (
                            compile_suc,
                            run_suc,
                            report_json,
                            exception,
                        ) = Util.run_inline_test(
                            project_name,
                            sha,
                            f"{inline_test_file_path}",
                            dep_file_path,
                            True,
                            run_inline_test_log_dir,
                            cached_objects_dir,
                        )
                        end_time = time.time()

                        if compile_suc == False:
                            mutant["compilation_failure"] = True
                            mutant["exception"] = exception
                        else:
                            mutant["compilation_failure"] = False

                        se.io.dump(mutation_log_file, report_json, se.io.Fmt.jsonPretty)
                except se.TimeoutException:
                    mutant_res[f"killed"] = False
                    mutant_res[f"time"] = 600
                    mutant_res["exception"] = "timeout"
                    updated_mutants.append(mutant)
                    res.append(mutant_res)
                    continue
                except Exception as e:
                    end_time = time.time()
                    mutant_res[f"killed"] = False
                    mutant_res[f"time"] = end_time - start_time
                    mutant_res["exception"] = Util.collect_exception_from_stacktrace(
                        traceback.format_exc()
                    )
                    print("exception", e)
                    updated_mutants.append(mutant)
                    res.append(mutant_res)
                    continue

                if compile_suc and run_suc:
                    mutant_res[f"killed"] = False
                else:
                    mutant_res[f"killed"] = True
                    mutant_res["exception"] = exception
                mutant_res[f"time"] = end_time - start_time
                print("mutant_res", mutant_res)
                updated_mutants.append(mutant)
                res.append(mutant_res)
        # se.io.dump(mutants_file, updated_mutants, se.io.Fmt.jsonPretty)
        if len(res) > 0:
            se.io.dump(
                res_file_path,
                res,
                se.io.Fmt.jsonPretty,
            )

    ################## Reduction ##################
    # python -m analysis.eval batch_get_r2_tests
    def batch_get_r2_tests(
        self,
        mutator: str = Macros.universalmutator,
        algo: str = Macros.greedy,
        test_project_name: str = None,
    ):
        """
        Batch process all projects to get the r2 tests.

        Args:
            mutator (str, optional): The tool used to generate mutants. Defaults to Macros.universalmutator.
            algo (str, optional): The algorithm used to minimize the tests. Defaults to Macros.greedy.
            test_project_name (str, optional): The name of the project to be tested. Defaults to None.
        """
        for stmt_type in [Macros.covered, Macros.uncovered]:
            for tool in [Macros.randoop, Macros.evosuite]:
                for project_name, sha in Util.get_project_names_list_with_sha():
                    if (
                        test_project_name is not None
                        and project_name != test_project_name
                    ):
                        continue
                    output_path = (
                        Macros.generated_tests_dir
                        / project_name
                        / f"{Macros.r2}-{stmt_type}-{tool}-{mutator}-{algo}.txt"
                    )

                    self.get_r2_tests(
                        project_name, sha, stmt_type, tool, mutator, algo, output_path
                    )

                if test_project_name is None:
                    # merge the results
                    # since we use greedy algorithm results in the paper, we combine the results of greedy algorithm into Macros.results/r2-universalmutator-greedy-passed-tests.txt
                    r2_tests_path = (
                        Macros.tests_pass_fail_dir
                        / f"{Macros.r2}-{stmt_type}-{tool}-{mutator}-{algo}-passed-tests.txt"
                    )
                    r2_tests = []
                    for project_name, sha in Util.get_project_names_list_with_sha():
                        if (
                            test_project_name is not None
                            and project_name != test_project_name
                        ):
                            continue
                        r2_tests_path_project = (
                            Macros.generated_tests_dir
                            / project_name
                            / f"{Macros.r2}-{stmt_type}-{tool}-{mutator}-{algo}.txt"
                        )
                        if r2_tests_path_project.exists():
                            r2_tests.extend(
                                se.io.load(r2_tests_path_project, se.io.Fmt.txtList)
                            )
                    se.io.dump(r2_tests_path, r2_tests, se.io.Fmt.txtList)

    def get_r2_tests(
        self,
        project_name: str,
        sha: str,
        stmt_type: str,
        tool: str,
        mutator: str,
        algo: str,
        output_path: str = None,
    ):
        """
        Get the r2 tests.

        Args:
            project_name (str): The name of the project.
            sha (str): The commit sha of the project.
            stmt_type (str): The type of statement.
            tool (str): The tool used to generate the tests.
            mutator (str): The type of mutator.
            algo (str): The algorithm used to minimize the tests.
            output_path (str): The path to save the results.
        """
        self.test_to_killed_mutants(
            project_name, sha, stmt_type, tool, mutator, Macros.r0
        )
        self.test_to_killed_mutants(
            project_name, sha, stmt_type, tool, mutator, Macros.r1
        )
        self.add_back_itests_kill_mutants(project_name, sha, stmt_type, tool, mutator)
        self.minimize_tests(project_name, sha, stmt_type, tool, mutator)
        self.add_back_itests_without_mutants(
            project_name, sha, stmt_type, tool, mutator
        )

        formatted_minimized_tests = []
        minimized_tests_path = (
            Macros.results_dir
            / "minimized"
            / f"{project_name}-{sha}-{stmt_type}-{tool}-{mutator}-{algo}.txt"
        )
        if minimized_tests_path.exists():
            minimized_tests = se.io.load(minimized_tests_path, se.io.Fmt.txtList)
            for minimized_test in minimized_tests:
                # mojohaus_properties-maven-plugin#org.codehaus.mojo.properties.ReadPropertiesMojo_382Test#testLine305()#r1
                project_name, fqn_with_lineno, test_name, test_source = (
                    minimized_test.split("#")
                )
                m = re.match(r"(.+)_(\d+)Test", fqn_with_lineno)
                fqn, target_stmt_lineno = m.group(1), m.group(2)
                itest_lineno = re.match(r"testLine(\d+)\(\)", test_name).group(1)
                formatted_minimized_tests.append(
                    f"{project_name};{fqn};{target_stmt_lineno};{itest_lineno};{test_source}"
                )

        itests_without_mutants = []
        itests_without_mutants_path = (
            Macros.results_dir
            / "itests-without-mutants"
            / f"{project_name}-{sha}-{stmt_type}-{tool}-{mutator}.txt"
        )
        if itests_without_mutants_path.exists():
            for f in (Macros.results_dir / "itests-without-mutants").glob(
                f"{project_name}-{sha}-{stmt_type}-{tool}-{mutator}.txt"
            ):
                itests_without_mutants.extend(se.io.load(f, se.io.Fmt.txtList))
            # format by adding test_source
            itests_without_mutants = [
                itest + ";" + Macros.r1 for itest in itests_without_mutants
            ]

        r2_tests = []
        r2_tests.extend(formatted_minimized_tests)
        r2_tests.extend(itests_without_mutants)
        if output_path is None:
            output_path = f"{Macros.generated_tests_dir}/{project_name}/{Macros.r2}-{stmt_type}-{tool}-{mutator}-{algo}.txt"
        if r2_tests:
            se.io.dump(output_path, r2_tests, se.io.Fmt.txtList)

    def test_to_killed_mutants(
        self,
        project_name: str,
        sha: str,
        stmt_type: str = Macros.uncovered,
        tool: str = Macros.evosuite,
        mutator: str = Macros.universalmutator,
        test_type: str = Macros.r0,
    ):
        """
        Get the killed mutants for each test.

        Args:
            project_name (str): The name of the project.
            sha (str): The commit sha of the project.
            test_type (str, optional): The test type. r0 or r1. Defaults to Macros.r0.
            stmt_type (str, optional): The statement type. covered or uncovered. Defaults to Macros.uncovered.
            tool (str, optional): The tool. randoop or evosuite. Defaults to Macros.evosuite.
            mutator (str, optional): The type of mutator. Available options are ["universalmutator", "major"]. Defaults to "universalmutator".
        """
        killed_mutants_file = (
            Macros.killed_mutants_dir
            / f"{project_name}-{test_type}-{stmt_type}-{tool}-{mutator}.json"
        )

        killed_mutants_res = []

        mutants = Util.get_mutants(project_name, sha, mutator, stmt_type)
        if not mutants:
            return

        for mutant in mutants:
            if "compilation_failure" in mutant and mutant["compilation_failure"]:
                continue
            # log/eval/AquaticInformatics_aquarius-sdk-java-8f4edb9-all-AquariusServerVersion_19Test.java-0-{mutator}.log
            mutant_index = mutant["id"]
            filepath = mutant["filepath"]
            linenumber = mutant["linenumber"]
            test_name = (
                filepath.split("/")[-1].replace(".java", "") + f"_{linenumber}Test.java"
            )
            mutation_res_file = (
                Macros.log_dir
                / "mutate-inline-tests"
                / f"{test_type}-{stmt_type}-{tool}-{mutator}"
                / f"{project_name}-{test_name.replace('.java', '')}-{mutant_index}.log"
            )
            if not mutation_res_file.exists():
                print(f"file not exist: {mutation_res_file}")
                continue
            report = se.io.load(mutation_res_file, se.io.Fmt.json)
            if report is None or "testcase" not in report["testsuite"]:
                print(f"{mutation_res_file} is null")
                continue
            test_cases = report["testsuite"]["testcase"]
            if not isinstance(test_cases, list):
                test_cases = [test_cases]
            for test_case in test_cases:
                if "failure" in test_case or "error" in test_case:
                    target_stmt_linenumber = (
                        test_case["@classname"]
                        .split(".")[-1]
                        .split("_")[-1]
                        .replace("Test", "")
                    )
                    inline_test_linenumber = (
                        test_case["@name"].replace("testLine", "").replace("()", "")
                    )
                    killed_mutants_item = {
                        "test_class_name": test_case["@classname"],
                        "test_method_name": test_case["@name"],
                        "target_stmt_linenumber": target_stmt_linenumber,
                        "inline_test_linenumber": inline_test_linenumber,
                        "killed_mutant_id": mutant_index,
                        "killed_mutant_file_path": filepath,
                    }
                    killed_mutants_res.append(killed_mutants_item)

        se.io.dump(
            killed_mutants_file,
            killed_mutants_res,
            se.io.Fmt.jsonPretty,
        )

    # python -m analysis.eval add_back_itests_kill_mutants
    def add_back_itests_kill_mutants(
        self,
        project_name: str,
        sha: str,
        stmt_type: str,
        tool: str,
        mutator: str = Macros.universalmutator,
    ):
        """
        Add back tests in r0 that can kill mutants not killed by tests in r1.

        Args:
            project_name (str): The name of the project.
            sha (str): The commit sha of the project.
            stmt_type (str): The type of statement. covered or uncovered.
            tool (str): The tool used to generate tests. randoop or evosuite.
            mutator (str, optional): The type of mutator. Defaults to "universalmutator".
        """
        # collect the mutants that are killed by r0
        killed_mutant_to_tests_dict = collections.defaultdict(set)
        killed_mutants_file = (
            Macros.killed_mutants_dir
            / f"{project_name}-{Macros.r0}-{stmt_type}-{tool}-{mutator}.json"
        )

        if not killed_mutants_file.exists():
            return []
        killed_mutants = se.io.load(killed_mutants_file, se.io.Fmt.json)
        for killed_mutant in killed_mutants:
            test_class_name = killed_mutant["test_class_name"]
            test_method_name = killed_mutant["test_method_name"]
            mutant_index = killed_mutant["killed_mutant_id"]
            killed_mutant_to_tests_dict[mutant_index].add(
                project_name + "#" + test_class_name + "#" + test_method_name
            )

        # load the mutantion results of r1
        if mutator in [Macros.universalmutator, Macros.major]:
            r1_mutants_result_file = (
                Macros.mutants_eval_res_dir
                / f"{Macros.r1}-{stmt_type}-{tool}-{mutator}"
                / f"{project_name}.json"
            )
        else:
            raise Exception("Invalid mutant type")

        if not r1_mutants_result_file.exists():
            return []
        r1_mutants_result = se.io.load(r1_mutants_result_file, se.io.Fmt.json)

        # for each mutant that is not killed by r1, add back the r0 tests that can kill the mutant
        mutants_to_add_back_tests = collections.defaultdict(set)
        for mutated_result in r1_mutants_result:
            index = mutated_result["id"]
            if mutated_result[f"killed"]:
                continue
            else:
                if index in killed_mutant_to_tests_dict:
                    # this mutant is not killed by r1 tests but killed by r0 tests
                    # add back the test that can kill the mutant
                    mutants_to_add_back_tests[f"{project_name}-{index}"].update(
                        killed_mutant_to_tests_dict[index]
                    )

        # all mutants to add back tests -> test to killed mutants
        addback_t2m = collections.defaultdict(set)
        for mutant, tests in mutants_to_add_back_tests.items():
            for test in tests:
                addback_t2m[test].add(mutant)
        # dump the results
        se.io.dump(
            Macros.killed_mutants_dir
            / "add-back-tests-to-killed-mutants"
            / f"{project_name}-{sha}-{stmt_type}-{tool}-{mutator}.txt",
            [
                test + "," + ",".join(sorted(mutants))
                for test, mutants in addback_t2m.items()
            ],
            se.io.Fmt.txtList,
        )

        # merge with r1 tests
        r1_t2m = self.get_test_to_killed_mutants(
            project_name, sha, Macros.r1, stmt_type, tool, mutator
        )
        merged_t2m = collections.defaultdict(set)
        for test, mutants in r1_t2m.items():
            merged_t2m[test + "#" + Macros.r1].update(mutants)
        for test, mutants in addback_t2m.items():
            merged_t2m[test + "#" + Macros.r0].update(mutants)

        if merged_t2m:
            se.io.dump(
                Macros.killed_mutants_dir
                / "merged-tests-to-killed-mutants"
                / f"{project_name}-{sha}-{stmt_type}-{tool}-{mutator}.txt",
                [
                    test + "," + ",".join(sorted(mutants))
                    for test, mutants in merged_t2m.items()
                ],
                se.io.Fmt.txtList,
            )

    def get_test_to_killed_mutants(
        self,
        project_name: str,
        sha: str,
        test_type: str,
        stmt_type: str,
        tool: str,
        mutator: str,
    ):
        test_to_killed_mutants_dict = collections.defaultdict(set)
        killed_mutants_file = (
            Macros.killed_mutants_dir
            / f"{project_name}-{test_type}-{stmt_type}-{tool}-{mutator}.json"
        )
        if not killed_mutants_file.exists():
            return test_to_killed_mutants_dict
        killed_mutants = se.io.load(killed_mutants_file, se.io.Fmt.json)
        for killed_mutant in killed_mutants:
            test_class_name = killed_mutant["test_class_name"]
            test_method_name = killed_mutant["test_method_name"]
            mutant_index = killed_mutant["killed_mutant_id"]
            test_to_killed_mutants_dict[
                project_name + "#" + test_class_name + "#" + test_method_name
            ].add(f"{project_name}-{mutant_index}")
        return test_to_killed_mutants_dict

    def minimize_tests(
        self,
        project_name: str,
        sha: str,
        stmt_type: str,
        tool: str,
        mutator: str = Macros.universalmutator,
    ):
        """
        Minimize the tests that can kill the mutants.

        Args:
            project_name (str): The name of the project.
            sha (str): The commit sha of the project.
            stmt_type (str): The type of statement. covered or uncovered.
            tool (str): The tool used to generate tests. randoop or evosuite.
            mutator (str, optional): The type of mutator. Defaults to "universalmutator".
        """
        data_file = (
            Macros.killed_mutants_dir
            / "merged-tests-to-killed-mutants"
            / f"{project_name}-{sha}-{stmt_type}-{tool}-{mutator}.txt"
        )
        if not data_file.exists():
            return

        for algorithm in Macros.test_minimization_algorithms:
            out_file = (
                Macros.results_dir
                / "minimized"
                / f"{project_name}-{sha}-{stmt_type}-{tool}-{mutator}-{algorithm}.txt"
            )
            self.minimize_tests_helper(algorithm, data_file, out_file)

    def minimize_tests_helper(self, algorithm: str, data_file: str, out_file: str):
        if not data_file.exists():
            print(f"{data_file} does not exist")
            return

        if not out_file.parent.exists():
            se.bash.run(f"mkdir -p {out_file.parent}")

        orig_file = se.io.mktmp("genie")
        se.bash.run(f"cut -d, -f1 '{data_file}' > '{orig_file}'", 0)
        # run test minimization scripts
        reduce_suite(
            data_file=data_file,
            orig_file=orig_file,
            algorithm=algorithm,
            out=out_file,
            tiebreak_map={},  # no tiebreak
        )
        # sort results
        selected_tests = se.io.load(out_file, se.io.Fmt.txtList)
        se.io.dump(out_file, sorted(selected_tests), se.io.Fmt.txtList)
        se.io.rm(orig_file)

    def add_back_itests_without_mutants(
        self, project_name: str, sha: str, stmt_type: str, tool: str, mutator: str
    ):
        """
        Add back the inline tests
        1. whose target statements are not mutated.
        2. whose target statements are mutated but no tests can kill the mutants.

        Args:
            project_name (str): The name of the project.
            sha (str): The commit sha of the project.
            stmt_type (str): The type of statement. covered or uncovered.
            tool (str): The tool used to generate tests. randoop or evosuite.
            mutator (str): The type of mutator.
        """
        # format of r1-passed-tests.txt
        # mp911de_logstash-gelf;biz.paluch.logging.gelf.wildfly.WildFlyJsonFormatter;119;120
        target_stmt_to_inline_tests = Util.get_target_stmt_to_inline_tests(
            Macros.tests_pass_fail_dir
            / f"{Macros.r1}-{stmt_type}-{tool}-passed-tests.txt"
        )
        mutated_target_stmts = set()

        for test_type in [Macros.r0, Macros.r1]:
            if mutator in [Macros.universalmutator, Macros.major]:
                killed_mutant_file = (
                    Macros.killed_mutants_dir
                    / f"{project_name}-{test_type}-{stmt_type}-{tool}-{mutator}.json"
                )
            else:
                raise Exception("unknown mutant type")

            if killed_mutant_file.exists():
                mutated_results = se.io.load(killed_mutant_file)
                for mutated_res in mutated_results:
                    # "test_class_name": "com.asana.resources.gen.PortfoliosBase_214Test"
                    classname = mutated_res["test_class_name"].split("_")[0]
                    mutated_target_stmt = f"{project_name};{classname};{mutated_res['target_stmt_linenumber']}"
                    mutated_target_stmts.add(mutated_target_stmt)

        print(f"{len(mutated_target_stmts)=}")
        not_mutated_inline_tests = set()
        for target_stmt, inline_tests in target_stmt_to_inline_tests.items():
            current_proj_name = target_stmt.split(";")[0]
            if current_proj_name != project_name:
                continue
            if target_stmt not in mutated_target_stmts:
                not_mutated_inline_tests.update(inline_tests)
        if not_mutated_inline_tests:
            output_path = (
                Macros.results_dir
                / "itests-without-mutants"
                / f"{project_name}-{sha}-{stmt_type}-{tool}-{mutator}.txt"
            )
            se.io.dump(output_path, not_mutated_inline_tests, se.io.Fmt.txtList)

    # python -m analysis.eval add_r2_tests_to_source_code
    def add_r2_tests_to_source_code(
        self, mutator: str = Macros.universalmutator, min_algo: str = Macros.greedy
    ):
        """Add the r2 tests to the source code.

        Args:
            mutator (str, optional): The mutator. universalmutator or major. Defaults to Macros.universalmutator.
            min_algo (str, optional): The algorithm used to minimize the tests. Defaults to Macros.greedy.
        """
        for stmt_type in [Macros.covered, Macros.uncovered]:
            for tool in [Macros.randoop, Macros.evosuite]:
                e2e_log_path = (
                    Macros.log_dir
                    / f"{Macros.r2}-inline-tests"
                    / f"{stmt_type}-{tool}-{mutator}-{min_algo}.log"
                )

                for project_name, sha in Util.get_project_names_list_with_sha():
                    self.add_merged_tests_to_log_file(
                        project_name, sha, stmt_type, tool, mutator, min_algo
                    )

                    inline_test_log_path = (
                        Macros.generated_tests_dir
                        / project_name
                        / f"{Macros.r2}-{stmt_type}-{tool}-inlinetests.txt"
                    )
                    if not os.path.exists(inline_test_log_path):
                        continue

                    proj_generated_tests_dir = f"{Macros.generated_tests_dir}/{project_name}/{Macros.r2}-{stmt_type}-{tool}"
                    se.io.mkdir(proj_generated_tests_dir, fresh=True)

                    self.parse_log(
                        project_name,
                        sha,
                        inline_test_log_path,
                        proj_generated_tests_dir,
                        e2e_log_path,
                    )

    # python -m analysis.eval add_merged_tests_to_log_file
    def add_merged_tests_to_log_file(
        self,
        project_name: str,
        sha: str,
        stmt_type: str,
        tool: str,
        mutator: str = Macros.universalmutator,
        min_algo: str = Macros.greedy,
    ):
        # load merged tests
        merged_tests_file = (
            Macros.generated_tests_dir
            / project_name
            / f"{Macros.r2}-{stmt_type}-{tool}-{mutator}-{min_algo}.txt"
        )
        if not merged_tests_file.exists():
            return
        merged_tests = se.io.load(merged_tests_file, se.io.Fmt.txtList)
        # each line:
        # Bernardo-MG_velocity-config-tool;com.bernardomg.velocity.tool.ConfigTool;200;205;r1
        res_file_path = (
            Macros.generated_tests_dir
            / f"{project_name}"
            / f"{Macros.r2}-{stmt_type}-{tool}-inlinetests.txt"
        )
        res_list = []
        # load class to inline tests
        class_line_no_to_r0_inline_test = self.line_number_to_test(
            stmt_type, tool, Macros.r0, project_name, sha
        )
        class_line_no_to_r1_inline_test = self.line_number_to_test(
            stmt_type, tool, Macros.r1, project_name, sha
        )
        for merged_test in merged_tests:
            tokens = merged_test.split(";")
            test_class = tokens[1]
            test_line_no = tokens[3]
            key = test_class + "#" + test_line_no
            if (
                merged_test.endswith(Macros.r0)
                and key in class_line_no_to_r0_inline_test
            ):
                res_list.append(class_line_no_to_r0_inline_test[key])
            elif (
                merged_test.endswith(Macros.r1)
                and key in class_line_no_to_r1_inline_test
            ):
                res_list.append(class_line_no_to_r1_inline_test[key])

        se.io.dump(res_file_path, res_list, se.io.Fmt.txtList)

    def line_number_to_test(
        self,
        stmt_type: str,
        tool: str,
        test_type: str,
        project_name: str,
        sha: str = None,
    ):
        if sha is None:
            sha = Util.get_sha(project_name)

        with se.io.cd(Macros.downloads_dir / project_name):
            se.bash.run("git clean -xfd")
            se.bash.run("git checkout .")
            se.bash.run(f"git checkout {sha}")

        line_no_to_test = dict()

        source_code_dir_path = (
            Macros.generated_tests_dir
            / f"{project_name}"
            / f"{test_type}-{stmt_type}-{tool}"
        )

        java_files = glob.glob(
            f"{source_code_dir_path}" + "/**/*.java",
            recursive=True,
        )
        for java_file in java_files:
            classlastname = java_file.replace(".java", "").split("/")[-1]
            java_file_content = se.io.load(java_file, se.io.Fmt.txtList)
            line_index = 0
            package_name = None
            while line_index < len(java_file_content):
                line = java_file_content[line_index]
                if line.strip().startswith("package") and package_name is None:
                    package_name = line.strip().replace(";", "").split(" ")[1].strip()
                    classname = f"{package_name}.{classlastname}"
                elif line.strip().startswith("itest"):
                    line_no = line_index + 1
                    inline_test_code = line.strip()
                    while not line.strip().endswith(";"):
                        line_index += 1
                        line = java_file_content[line_index]
                        inline_test_code += line.strip()
                    # /home/user/projects/exli-internal/_downloads/wmixvideo_nfe/src/main/java/com/fincatto/documentofiscal/validadores/DFBigDecimalValidador.java;83;itest("Unit", 83).given(tamanho,7).given(valor,"50.xml").given(posicaoPontoFlutuante,2).checkFalse(group());
                    target_stmt_line_no = (
                        inline_test_code.split(")")[0].split(",")[-1].strip()
                    )
                    # find the java file path with class name
                    filepaths = glob.glob(
                        f"{Macros.downloads_dir}/{project_name}"
                        + f"/**/{classname.replace(r'.', r'/')}.java",
                        recursive=True,
                    )
                    if len(filepaths) != 1:
                        print(filepaths)
                        raise Exception(
                            f"cannot find the file path for {classname.replace(r'.', r'/')}.java in {project_name}"
                        )
                    line_no_to_test[classname + "#" + str(line_no)] = (
                        filepaths[0]
                        + ";"
                        + target_stmt_line_no
                        + ";"
                        + inline_test_code
                    )
                line_index += 1
        return line_no_to_test

    ###################### Mutation analysis #########################
    # python -m analysis.eval mutation_analysis_examples --stmt_type "uncovered"
    def mutation_analysis_examples(self, stmt_type: str):
        test_type = Macros.r0
        mutator = Macros.universalmutator
        res_dir = (
            Macros.examples_dir / "manual-check" / f"{stmt_type}-mutation-analysis"
        )

        mutants = collections.defaultdict(list)

        if stmt_type == Macros.uncovered:
            test_type_list = [
                f"{test_type}-{stmt_type}-{Macros.randoop}-{mutator}",
                f"{test_type}-{stmt_type}-{Macros.evosuite}-{mutator}",
            ]
        elif stmt_type == Macros.covered:
            test_type_list = [
                f"{test_type}-{stmt_type}-{Macros.randoop}-{mutator}",
                f"{test_type}-{stmt_type}-{Macros.evosuite}-{mutator}",
                Macros.r0,  # baseline
                Macros.unit,
            ]
        for project_name, sha in Util.get_project_names_list_with_sha():
            results_list = Util.get_killed_mutants(project_name, sha, test_type_list)
            if len(results_list) != len(test_type_list):
                continue
            ms = Util.get_mutants(project_name, sha, mutator, stmt_type)
            if stmt_type == Macros.uncovered:
                mutants_killed_by_randoop_its_only = list(
                    results_list[0] - results_list[1]
                )
                mutants_killed_by_evosuite_its_only = list(
                    results_list[1] - results_list[0]
                )
            elif stmt_type == Macros.covered:
                mutants_killed_by_randoop_its_only = list(
                    results_list[0]
                    - results_list[1]
                    - results_list[2]
                    - results_list[3]
                )
                mutants_killed_by_evosuite_its_only = list(
                    results_list[1]
                    - results_list[0]
                    - results_list[2]
                    - results_list[3]
                )

            mutants["randoop-its-only"].extend(
                [
                    Util.get_mutant_by_id(ms, mutant_id)
                    for mutant_id in mutants_killed_by_randoop_its_only
                ]
            )
            mutants["evosuite-its-only"].extend(
                [
                    Util.get_mutant_by_id(ms, mutant_id)
                    for mutant_id in mutants_killed_by_evosuite_its_only
                ]
            )

            if stmt_type == Macros.covered:
                mutants_killed_by_baseline_only = list(
                    results_list[2]
                    - results_list[0]
                    - results_list[1]
                    - results_list[3]
                )
                mutants_killed_by_unit_only = list(
                    results_list[3]
                    - results_list[0]
                    - results_list[1]
                    - results_list[2]
                )
                mutants["exli-only"].extend(
                    [
                        Util.get_mutant_by_id(ms, mutant_id)
                        for mutant_id in mutants_killed_by_baseline_only
                    ]
                )
                mutants["unit-only"].extend(
                    [
                        Util.get_mutant_by_id(ms, mutant_id)
                        for mutant_id in mutants_killed_by_unit_only
                    ]
                )

        target_stmts_with_its_file = (
            Macros.examples_dir / f"{stmt_type}-predicted-results.json"
        )
        target_stmts_with_its = se.io.load(target_stmts_with_its_file, se.io.Fmt.json)

        for key, value in mutants.items():
            for m in value:
                for target_stmt_with_its in target_stmts_with_its:
                    project, file_path, line_num = Util.parse_url(
                        target_stmt_with_its["url"]
                    )
                    if int(m["linenumber"]) == int(line_num) and m["filepath"].endswith(
                        file_path
                    ):
                        m[Macros.randoop] = target_stmt_with_its[Macros.randoop]
                        m[Macros.evosuite] = target_stmt_with_its[Macros.evosuite]
                        m["exli"] = target_stmt_with_its["exli"]
                        m["url"] = target_stmt_with_its["url"]
                        break
            se.io.dump(res_dir / f"{key}.json", value, se.io.Fmt.jsonPretty)

        data_file = latex.File(
            Macros.table_dir / f"data-{stmt_type}-killed-only-mutation-analysis.tex"
        )
        statements = collections.defaultdict(set)
        for key, value in mutants.items():
            data_file.append_macro(
                latex.Macro(f"{stmt_type}-num-killed-mutants-{key}", len(value))
            )
            for m in value:
                statements[key].add(m["filepath"] + ":" + str(m["linenumber"]))
        for key, value in statements.items():
            data_file.append_macro(
                latex.Macro(f"{stmt_type}-num-stmts-{key}", len(value))
            )

        test_to_no_its = collections.defaultdict(list)
        for key, value in mutants.items():
            if stmt_type == Macros.uncovered:
                for m in value:
                    if Macros.randoop in key and len(m[Macros.evosuite]) == 0:
                        test_to_no_its["randoop-only-evosuite-no-its"].append(
                            m["filepath"] + ":" + str(m["linenumber"])
                        )
                    if Macros.evosuite in key and len(m[Macros.randoop]) == 0:
                        test_to_no_its["evosuite-only-randoop-no-its"].append(
                            m["filepath"] + ":" + str(m["linenumber"])
                        )
            elif stmt_type == Macros.covered:
                for m in value:
                    if (
                        Macros.randoop in key
                        and len(m[Macros.evosuite]) == 0
                        and len(m["exli"]) == 0
                    ):
                        test_to_no_its["randoop-only-evosuite-exli-no-its"].append(
                            m["filepath"] + ":" + str(m["linenumber"])
                        )
                    if (
                        Macros.evosuite in key
                        and len(m[Macros.randoop]) == 0
                        and len(m["exli"]) == 0
                    ):
                        test_to_no_its["evosuite-only-randoop-exli-no-its"].append(
                            m["filepath"] + ":" + str(m["linenumber"])
                        )
                    if (
                        "exli" in key
                        and len(m[Macros.randoop]) == 0
                        and len(m[Macros.evosuite]) == 0
                    ):
                        test_to_no_its["exli-only-randoop-evosuite-no-its"].append(
                            m["filepath"] + ":" + str(m["linenumber"])
                        )
                    if (
                        "unit" in key
                        and len(m[Macros.randoop]) == 0
                        and len(m[Macros.evosuite]) == 0
                    ):
                        test_to_no_its["unit-only-randoop-evosuite-no-its"].append(
                            m["filepath"] + ":" + str(m["linenumber"])
                        )
        for key, value in test_to_no_its.items():
            data_file.append_macro(
                latex.Macro(f"{stmt_type}-num-killed-mutants-{key}", len(value))
            )
            data_file.append_macro(
                latex.Macro(f"{stmt_type}-num-stmts-{key}", len(set(value)))
            )
        data_file.save()

    # python -m analysis.eval inline_tests_examples_uncovered_dataset
    def inline_tests_examples_uncovered_dataset(self):
        # In Uncovered312 Dataset
        exli_uncovered_stmts = Util.get_its_uncovered_stmts()
        # Number of statements that are covered by failing inline tests
        exli_stmts_with_its_to_tests = collections.defaultdict(list)
        for project_name, sha in Util.get_project_names_list_with_sha():
            inline_tests_file = (
                Macros.exlidata_dir
                / "generated-tests"
                / f"{project_name}-{sha}"
                / f"{Macros.r0}-inlinetests.txt"
            )
            inline_tests = se.io.load(inline_tests_file, se.io.Fmt.txtList)
            for inline_test in inline_tests:
                tokens = inline_test.split(";")
                s = tokens[0].split("_downloads")[1] + tokens[1]
                exli_stmts_with_its_to_tests[s].append(tokens[2])
        # Remove the statements that are covered by passing inline tests
        stmts_with_failed_its = []
        for s in exli_uncovered_stmts:
            s["url"] = Util.get_github_url(
                s["project"],
                Util.get_sha(s["project"]),
                s["filename"].split(s["project"] + r"/")[-1],
                s["line_number"],
            )
            if s["filename"] + s["line_number"] in exli_stmts_with_its_to_tests:
                s["inline-tests"] = exli_stmts_with_its_to_tests[
                    s["filename"] + s["line_number"]
                ]
                s["reason"] = ""
                stmts_with_failed_its.append(s)

        se.io.dump(
            Macros.examples_dir
            / "manual-check"
            / "exli-uncovered-stmts-with-failing-its.json",
            stmts_with_failed_its,
            se.io.Fmt.jsonPretty,
        )

        # Genie uncovered statements
        genie_stmts_with_its_to_tests = collections.defaultdict(list)
        for project_name in Util.get_uncovered_project_names_list():
            for tool in [Macros.randoop, Macros.evosuite]:
                inline_tests_file = (
                    Macros.generated_tests_dir
                    / f"{project_name}"
                    / f"{Macros.r0}-{Macros.uncovered}-{tool}-inlinetests.txt"
                )
                if not inline_tests_file.exists():
                    print(f"{inline_tests_file} does not exist")
                    continue
                inline_tests = se.io.load(inline_tests_file, se.io.Fmt.txtList)
                for inline_test in inline_tests:
                    tokens = inline_test.split(";")
                    s = tokens[0].split("_downloads")[1] + tokens[1]
                    genie_stmts_with_its_to_tests[s].append(tokens[2])

        genie_covered_stmts = set()
        for test_type in [Macros.r0, Macros.r1]:
            for tool in [Macros.randoop, Macros.evosuite]:
                passed_tests_file = f"{Macros.tests_pass_fail_dir}/{test_type}-{Macros.uncovered}-{tool}-passed-tests.txt"
                passed_tests = se.io.load(passed_tests_file, se.io.Fmt.txtList)
                for passed_test in passed_tests:
                    tokens = passed_test.split(";")
                    # project;class;target_stmt_lineno;itest_lineno
                    genie_covered_stmts.add(";".join(tokens[:3]))
        genie_uncovered_stmts = exli_uncovered_stmts.copy()
        for stmt in exli_uncovered_stmts:
            if (
                stmt["project"]
                + ";"
                + Util.get_full_class_name(stmt["filename"])
                + ";"
                + stmt["line_number"]
                in genie_covered_stmts
            ):
                genie_uncovered_stmts.remove(stmt)

        stmts_with_failed_its_set = set(
            [stmt["filename"] + stmt["line_number"] for stmt in stmts_with_failed_its]
        )
        for stmt in genie_uncovered_stmts:
            # check if genie uncovered statements are subset of exli uncovered statements with failing inline tests
            key = stmt["filename"] + stmt["line_number"]
            if key in stmts_with_failed_its_set:
                stmt["in-exli-stmt-with-failing-tests"] = True
            else:
                stmt["in-exli-stmt-with-failing-tests"] = False

            if "inline-tests" in stmt:
                del stmt["inline-tests"]
            stmt["inline-tests"] = genie_stmts_with_its_to_tests[key]

            stmt["reason"] = ""
        se.io.dump(
            Macros.examples_dir / "manual-check" / "genie-uncovered-stmts-uncovereddataset.json",
            genie_uncovered_stmts,
            se.io.Fmt.jsonPretty,
        )
        
    # python -m analysis.eval inline_tests_examples_covered_dataset
    def inline_tests_examples_covered_dataset(self):
        # statements that are not covered by Genie but covered by ExLi
        exli_covered_stmts = Util.get_its_covered_stmts()
        
        # genie covered stmts
        genie_covered_stmts = set()
        for test_type in [Macros.r0, Macros.r1]:
            for tool in [Macros.randoop, Macros.evosuite]:
                passed_tests_file = f"{Macros.tests_pass_fail_dir}/{test_type}-{Macros.covered}-{tool}-passed-tests.txt"
                passed_tests = se.io.load(passed_tests_file, se.io.Fmt.txtList)
                for passed_test in passed_tests:
                    tokens = passed_test.split(";")
                    # project;class;target_stmt_lineno
                    genie_covered_stmts.add(";".join(tokens[:3]))
        # genie uncovered stmts
        genie_uncovered_stmts = []
        for stmt in exli_covered_stmts:
            key = stmt["project"] + ";" + Util.file_path_to_class_name(stmt["filename"]) + ";" + stmt["line_number"]
            if key not in genie_covered_stmts:
                genie_uncovered_stmts.append(stmt)
        print(f"{len(genie_uncovered_stmts)=}")
        se.io.dump(
            Macros.examples_dir / "manual-check" / "genie-uncovered-stmts-covereddataset.json",
            genie_uncovered_stmts,
            se.io.Fmt.jsonPretty,
        )      
    
if __name__ == "__main__":
    se.log.setup(Macros.log_file, se.log.WARNING)
    logging.getLogger("extracted").setLevel(logging.WARNING)
    CLI(EvalExtracted, as_positional=False)
