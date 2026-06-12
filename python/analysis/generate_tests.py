from jsonargparse import CLI
from util import Util
from macros import Macros

import seutil as se
import collections
import time
import os


class GenerateTests:
    # python -m analysis.generate_tests generate_inline_tests --tool=randoop --stmt_type=covered
    def generate_inline_tests(
        self,
        tool: str,
        stmt_type: str,
        project: str = None,
        force_generate: bool = False,
    ):
        log_dir = Macros.log_dir / tool
        e2e_log_path = log_dir / f"run-{tool}-{stmt_type}.log"
        # File to store the e2e time
        e2e_time_path = Macros.results_dir / "time" / f"extract-target-stmts.json"
        if e2e_time_path.exists():
            e2e_time = se.io.load(e2e_time_path, se.io.Fmt.jsonPretty)
        else:
            e2e_time = dict()
        # Clear the log file.
        se.io.dump(e2e_log_path, [], se.io.Fmt.txtList)

        # When tool is "genie", run the script for each tool.
        if tool != Macros.randoop and tool != Macros.evosuite and tool != Macros.genie:
            se.io.dump(
                e2e_log_path,
                [f"Unknown tool: {tool}"],
                se.io.Fmt.txtList,
                append=True,
            )
            return

        if tool == Macros.genie:
            tools = [Macros.evosuite, Macros.randoop]
        else:
            tools = [tool]

        # Install mlinline.
        with se.io.cd(Macros.java_genie_dir):
            se.bash.run("mvn install -DskipTests", 0)
        # Extract statement to a method.
        if stmt_type == Macros.uncovered:
            stmts = Util.get_its_uncovered_stmts()
        elif stmt_type == Macros.covered:
            stmts = Util.get_its_covered_stmts()
        else:
            se.io.dump(
                e2e_log_path,
                [f"Unknown statement type: {stmt_type}"],
                se.io.Fmt.txtList,
                append=True,
            )
            return
        proj_to_file_to_stmts = collections.defaultdict(
            lambda: collections.defaultdict(list)
        )
        for stmt in stmts:
            project_name = stmt["project"]
            file_path = stmt["filename"]
            proj_to_file_to_stmts[project_name][file_path].append(stmt)
        # Build the project to uncovered stmts mapping.
        for project_name, file_to_stmt in proj_to_file_to_stmts.items():
            if project is not None and project_name != project:
                continue

            try:
                e2e_time_start = time.time()
                sha = Util.get_sha(project_name)
                deps_file_path = (
                    f"{Macros.generated_tests_dir}/{project_name}/{tool}-deps.txt"
                )
                classpath_list_path = (
                    f"{Macros.generated_tests_dir}/{project_name}/classpath-list.txt"
                )
                Util.prepare_project_for_test_generation(
                    project_name, sha, deps_file_path, classpath_list_path, e2e_log_path
                )

                proj_generated_tests_dir = (
                    f"{Macros.generated_tests_dir}/{project_name}"
                )
                r0_inline_test_path = (
                    f"{proj_generated_tests_dir}/r0-{stmt_type}-{tool}-inlinetests.txt"
                )
                if os.path.exists(r0_inline_test_path):
                    se.bash.run(f"rm -rf {r0_inline_test_path}")
                r1_inline_test_path = (
                    f"{proj_generated_tests_dir}/r1-{stmt_type}-{tool}-inlinetests.txt"
                )
                if os.path.exists(r1_inline_test_path):
                    se.bash.run(f"rm -rf {r1_inline_test_path}")

                ####################### Generate tests with one seed #######################
                for tool_item in tools:
                    if project_name == "maxmind_geoip-api-java":
                        # This project has tests that will change the permission of the project directory.
                        se.bash.run(
                            f"chmod -R 755 {Macros.downloads_dir}/maxmind_geoip-api-java"
                        )
                    generated_unit_tests_dir = (
                        Macros.generated_tests_dir
                        / f"{project_name}"
                        / f"{stmt_type}-stmts-{tool_item}-tests"
                    )
                    if force_generate:
                        se.bash.run(f"rm -rf {generated_unit_tests_dir}")
                    if not generated_unit_tests_dir.exists():
                        print(f"Start generating tests with {tool_item}...")
                        # Extract target statements into methods.
                        extract_stmts_time_start = time.time()
                        for file_path, stmts in file_to_stmt.items():
                            line_numbers = ",".join(
                                [stmt["line_number"] for stmt in stmts]
                            )
                            file_path = f"{Macros.downloads_dir}" + file_path
                            se.io.dump(
                                e2e_log_path,
                                [
                                    f"Extract target statements: {project_name} {file_path} {line_numbers}"
                                ],
                                se.io.Fmt.txtList,
                                append=True,
                            )
                            Util.extract_stmt_to_method(
                                project_name,
                                file_path,
                                line_numbers,
                                deps_file_path,
                                False,
                                r0_inline_test_path,
                                r1_inline_test_path,
                                None,
                                e2e_log_path,
                            )
                        extract_stmts_time_end = time.time()
                        e2e_time[
                            f"{project_name}-{tool_item}-{stmt_type}-extract-time"
                        ] = (extract_stmts_time_end - extract_stmts_time_start)
                        # Recompile because there are new Java files.
                        self.recompile_project_and_update_classpath(
                            project_name, classpath_list_path
                        )

                        if tool_item == Macros.evosuite:
                            # Select newly added classes with extracted target statements as target for EvoSuite.
                            subset_of_classes = []
                            evosuite_classpath_list_path = f"{Macros.generated_tests_dir}/{project_name}/evosuite-classpath-list.txt"
                            classpath_list = se.io.load(
                                classpath_list_path, se.io.Fmt.txtList
                            )
                            for class_path in classpath_list:
                                class_name = class_path.split(".")[-1]
                                if "_" in class_name:
                                    line_number = class_name.split("_")[-1]
                                    # Check if line_number is an integer.
                                    try:
                                        int(line_number)
                                        subset_of_classes.append(class_path)
                                    except ValueError:
                                        pass
                            se.io.dump(
                                evosuite_classpath_list_path,
                                subset_of_classes,
                                se.io.Fmt.txtList,
                            )

                        # Generate tests with tool.
                        generate_tests_time_start = time.time()
                        self.generate_tests_with_one_seed(
                            project_name,
                            tool_item,
                            generated_unit_tests_dir,
                            log_dir,
                            Macros.default_seed,
                            deps_file_path,
                            (
                                classpath_list_path
                                if tool_item == Macros.randoop
                                else evosuite_classpath_list_path
                            ),
                        )
                        generate_tests_time_end = time.time()
                        e2e_time[
                            f"{project_name}-{tool_item}-{stmt_type}-generate-time"
                        ] = (generate_tests_time_end - generate_tests_time_start)

                ####################### Execute tests #######################
                print(f"Start executing tests generated by {tool.capitalize()}...")
                # Extract target statements into methods.
                for file_path, stmts in file_to_stmt.items():
                    line_numbers = ",".join([stmt["line_number"] for stmt in stmts])
                    file_path = f"{Macros.downloads_dir}" + file_path
                    Util.extract_stmt_to_method(
                        project_name,
                        file_path,
                        line_numbers,
                        deps_file_path,
                        True,
                        r0_inline_test_path,
                        r1_inline_test_path,
                        None,
                        e2e_log_path,
                    )
                # Recompile because there are new Java files.
                self.recompile_project_and_update_classpath(
                    project_name, classpath_list_path
                )
                # Run the tests.
                run_tests_log_path = (
                    log_dir / f"{project_name}-{tool}-{stmt_type}-generated-tests.log"
                )
                execute_time_start = time.time()
                for tool_item in tools:
                    self.execute_tests(
                        tool_item,
                        project_name,
                        generated_unit_tests_dir,
                        run_tests_log_path,
                        deps_file_path,
                    )

                ################################## Save serialized data ##################################
                serialized_data_dir = f"{proj_generated_tests_dir}/{Macros.INLINE_GEN_DIR_NAME}-{stmt_type}-stmts-{tool}-tests"
                if os.path.exists(serialized_data_dir):
                    se.bash.run(f"rm -rf {serialized_data_dir}")
                se.bash.run(
                    f"cp -r {Macros.downloads_dir}/{project_name}/{Macros.INLINE_GEN_DIR_NAME} {serialized_data_dir}"
                )

                execute_time_end = time.time()
                e2e_time[f"{project_name}-{tool}-{stmt_type}-execute-time"] = (
                    execute_time_end - execute_time_start
                )
            except Exception as e:
                print(e)
                se.io.dump(
                    e2e_log_path,
                    [f"Exception: {e}"],
                    se.io.Fmt.txtList,
                    append=True,
                )
                continue
            finally:
                e2e_time_end = time.time()
                e2e_time[f"{project_name}-{tool}-{stmt_type}-e2e-time"] = (
                    e2e_time_end - e2e_time_start
                )
        se.io.dump(e2e_time_path, e2e_time, se.io.Fmt.jsonPretty)

    def recompile_project_and_update_classpath(
        self, project_name: str, classpath_list_path: str
    ):
        with se.io.cd(f"{Macros.downloads_dir}/{project_name}"):
            # Recompile because there are new Java files.
            se.bash.run("mvn test-compile " + Macros.SKIPS, 0)
            # Update the classpath list.
            classpath_list = Util.find_classes()
            se.io.dump(classpath_list_path, classpath_list, se.io.Fmt.txtList)

    def generate_tests_with_one_seed(
        self,
        project_name: str,
        test_type: str = Macros.randoop,
        output_dir: str = None,
        log_dir: str = None,
        seed: int = Macros.default_seed,
        dep_file_path: str = None,
        classpath_list_path: str = None,
    ):
        if test_type == Macros.randoop:
            res = Util.generate_randoop_tests(
                project_name,
                seed,
                output_dir,
                log_dir,
                100,
                dep_file_path,
                classpath_list_path,
            )
            Util.fix_randoop_generated_tests_helper(project_name, output_dir)
        elif test_type == Macros.evosuite:
            res = Util.generate_evosuite_tests(
                project_name,
                seed,
                output_dir,
                log_dir,
                120,
                dep_file_path,
                classpath_list_path,
            )
        else:
            res = f"Unknown test type: {test_type}"
        print(f"When seed is {seed}, {res}")

    # python -m analysis.generate_tests execute_tests --tool=randoop
    def execute_tests(
        self,
        tool: str,
        project: str,
        generated_tests_dir: str,
        log_path: str,
        deps_file_path: str,
    ):
        Util.copy_jacoco_extension()
        Util.configure_file(tool.capitalize())
        if tool == Macros.evosuite:
            if deps_file_path is None:
                raise Exception("deps_file_path is None")
            Util.run_evosuite_command_line(
                project, generated_tests_dir, log_path, deps_file_path
            )
        elif tool == Macros.randoop:
            Util.run_randoop(project, generated_tests_dir, log_path)
        else:
            raise Exception(f"Unknown tool: {tool}")
        Util.remove_jacoco_extension()

    # python -m analysis.generate_tests check_xml_files
    def check_xml_files(self):
        """Check the existence of the .xml files in the directories that start with .inlinegen-.
        """
        for project_name in Util.get_project_names_list():
            generated_proj_dir = Macros.generated_tests_dir / project_name
            # iterate the directory and find all the directories that start with .inlinegen-
            for item in os.listdir(generated_proj_dir):
                if item.startswith(".inlinegen-"):
                    # check if there is a .xml file in the directory
                    serialized_data_dir = generated_proj_dir / item / "serialized-data"
                    serialized_data_to_path = (
                        generated_proj_dir / item / "serialized-data-to-path.txt"
                    )
                    if not serialized_data_dir.exists():
                        print(f"{project_name}: {serialized_data_dir} does not exist.")
                        continue
                    if not serialized_data_to_path.exists():
                        print(
                            f"{project_name}: {serialized_data_to_path} does not exist."
                        )
                        continue
                    serialized_data_to_path_list = se.io.load(
                        serialized_data_to_path, se.io.Fmt.txtList
                    )
                    for serialized_data_to_path_item in serialized_data_to_path_list:
                        xml_file_name = serialized_data_to_path_item.split(";")[
                            -1
                        ].replace('"', "")
                        xml_file_path = serialized_data_dir / xml_file_name
                        if not xml_file_path.exists():
                            print(f"{project_name}: {xml_file_path} does not exist.")
                            continue


if __name__ == "__main__":
    CLI(GenerateTests, as_positional=False)
